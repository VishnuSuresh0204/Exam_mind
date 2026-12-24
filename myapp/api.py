"""JSON REST API for ExamMind.

Mirrors all student, admin, and ML workflows defined in models.py, views.py,
and ml.py using Django's native JsonResponse and session authentication.
"""

from __future__ import annotations

import json
import random
from datetime import timedelta

from django.contrib.auth import authenticate, login as auth_login, logout as auth_logout
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Avg, Count, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from . import ml
from .models import (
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


# ==========================================
# SERIALIZERS & RESPONSE HELPERS
# ==========================================

def _ok(data: dict | list | None = None, status: int = 200, message: str | None = None) -> JsonResponse:
    payload: dict = {'ok': True}
    if message:
        payload['message'] = message
    if data is not None:
        payload['data'] = data
    return JsonResponse(payload, status=status)


def _error(message: str, status: int = 400, errors: dict | None = None) -> JsonResponse:
    payload: dict = {'ok': False, 'error': message}
    if errors:
        payload['errors'] = errors
    return JsonResponse(payload, status=status)


def _parse_body(request) -> tuple[dict | None, JsonResponse | None]:
    if request.content_type and 'application/json' in request.content_type:
        if not request.body:
            return {}, None
        try:
            data = json.loads(request.body.decode('utf-8'))
            if not isinstance(data, dict):
                return None, _error('JSON payload must be an object.', status=400)
            return data, None
        except (ValueError, UnicodeDecodeError):
            return None, _error('Invalid JSON payload.', status=400)
    return request.POST.dict(), None


def _require_user(request) -> tuple[UserRegistration | None, JsonResponse | None]:
    if 'userid' not in request.session:
        return None, _error('Authentication required.', status=401)
    if request.session.get('usertype') != 'User':
        return None, _error('Student access required.', status=403)
    profile = UserRegistration.objects.select_related('login').filter(
        login_id=request.session['userid'],
        login__is_active=True,
    ).first()
    if not profile:
        return None, _error('Active student profile not found.', status=403)
    return profile, None


def _require_admin(request) -> tuple[Login | None, JsonResponse | None]:
    if 'userid' not in request.session:
        return None, _error('Authentication required.', status=401)
    if request.session.get('usertype') != 'Admin':
        return None, _error('Admin access required.', status=403)
    admin_user = Login.objects.filter(
        id=request.session['userid'],
        is_active=True,
    ).first()
    if not admin_user:
        return None, _error('Active admin account not found.', status=403)
    return admin_user, None


def _serialize_user(profile: UserRegistration) -> dict:
    return {
        'id': profile.id,
        'login_id': profile.login_id,
        'username': profile.login.username,
        'name': profile.name,
        'email': profile.email,
        'phone': profile.phone,
        'address': profile.address,
        'is_active': profile.login.is_active,
        'profile_image': profile.profile_image.url if profile.profile_image else None,
        'created_at': profile.created_at.isoformat(),
        'updated_at': profile.updated_at.isoformat(),
    }


def _serialize_material(material: StudyMaterial) -> dict:
    return {
        'id': material.id,
        'user_id': material.user_id,
        'title': material.title,
        'pdf_file': material.pdf_file.url if material.pdf_file else None,
        'status': material.status,
        'has_extracted_text': bool(material.extracted_text),
        'extracted_text_length': len(material.extracted_text or ''),
        'total_topics': getattr(material, 'total_topics', material.topics.count()),
        'uploaded_at': material.uploaded_at.isoformat(),
        'processed_at': material.processed_at.isoformat() if material.processed_at else None,
    }


def _serialize_topic(topic: Topic) -> dict:
    return {
        'id': topic.id,
        'material_id': topic.material_id,
        'material_title': topic.material.title,
        'title': topic.title,
        'summary': topic.summary,
        'source_text': topic.source_text,
        'total_questions': getattr(topic, 'total_questions', topic.questions.count()),
        'created_at': topic.created_at.isoformat(),
    }


def _serialize_question(q: Question, include_answer: bool = True) -> dict:
    data = {
        'id': q.id,
        'topic_id': q.topic_id,
        'topic_title': q.topic.title,
        'question_type': q.question_type,
        'question_text': q.question_text,
        'option_a': q.option_a,
        'option_b': q.option_b,
        'option_c': q.option_c,
        'option_d': q.option_d,
        'created_at': q.created_at.isoformat(),
    }
    if include_answer:
        data['correct_answer'] = q.correct_answer
        data['explanation'] = q.explanation
    return data


def _serialize_exam(exam: Exam) -> dict:
    return {
        'id': exam.id,
        'user_id': exam.user_id,
        'title': exam.title,
        'topics': [{'id': t.id, 'title': t.title} for t in exam.topics.all()],
        'question_count': exam.question_count,
        'time_limit_minutes': exam.time_limit_minutes,
        'total_attempts': getattr(exam, 'total_attempts', exam.attempts.count()),
        'created_at': exam.created_at.isoformat(),
    }


def _serialize_attempt(attempt: ExamAttempt) -> dict:
    return {
        'id': attempt.id,
        'exam_id': attempt.exam_id,
        'exam_title': attempt.exam.title,
        'user_id': attempt.user_id,
        'student_name': attempt.user.name,
        'score': attempt.score,
        'total_marks': attempt.total_marks,
        'percentage': attempt.percentage,
        'status': attempt.status,
        'started_at': attempt.started_at.isoformat(),
        'completed_at': attempt.completed_at.isoformat() if attempt.completed_at else None,
        'feedback': attempt.feedback,
        'revision_tips': attempt.revision_tips,
    }


def _serialize_notification(n: Notification) -> dict:
    return {
        'id': n.id,
        'user_id': n.user_id,
        'title': n.title,
        'message': n.message,
        'is_read': n.is_read,
        'created_at': n.created_at.isoformat(),
    }


# ==========================================
# 1. AUTHENTICATION API
# ==========================================

@csrf_exempt
def api_register(request):
    if request.method != 'POST':
        return _error('Method not allowed.', status=405)

    data, err = _parse_body(request)
    if err:
        return err

    name = (data.get('name') or '').strip()
    username = (data.get('username') or '').strip()
    email = (data.get('email') or '').strip()
    phone = (data.get('phone') or '').strip()
    address = (data.get('address') or '').strip()
    password = data.get('password') or ''
    confirm_password = data.get('confirm_password') or ''
    profile_image = request.FILES.get('profile_image')

    if not all([name, username, email, password, confirm_password]):
        return _error('Please fill all required fields.')

    try:
        validate_email(email)
    except ValidationError:
        return _error('Invalid email address.')

    if password != confirm_password:
        return _error('Passwords do not match.')

    if Login.objects.filter(username=username).exists():
        return _error('Username already exists.')

    if Login.objects.filter(email=email).exists() or UserRegistration.objects.filter(email=email).exists():
        return _error('Email already exists.')

    with transaction.atomic():
        login_user = Login.objects.create_user(
            username=username,
            email=email,
            password=password,
            user_type='User',
            view_pass=password,
            is_active=False,
        )
        profile = UserRegistration.objects.create(
            login=login_user,
            name=name,
            email=email,
            phone=phone,
            address=address,
            profile_image=profile_image,
        )

    return _ok(
        {'user': _serialize_user(profile)},
        status=201,
        message='Registration completed. Please wait for admin approval.',
    )


@csrf_exempt
def api_login(request):
    if request.method != 'POST':
        return _error('Method not allowed.', status=405)

    data, err = _parse_body(request)
    if err:
        return err

    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    if not username or not password:
        return _error('Username and password are required.')

    user = authenticate(request, username=username, password=password)
    if user is None:
        candidate = Login.objects.filter(username=username).first()
        if candidate and not candidate.is_active and candidate.check_password(password):
            return _error('Your account is pending approval or has been blocked.', status=403)
        return _error('Invalid username or password.', status=401)

    if not user.is_active:
        return _error('Your account is pending approval or has been blocked.', status=403)

    if user.is_superuser or user.user_type == 'Admin':
        usertype = 'Admin'
    elif user.user_type == 'User':
        usertype = 'User'
    else:
        return _error('Invalid user type.', status=403)

    auth_login(request, user)
    request.session['userid'] = user.id
    request.session['username'] = user.username
    request.session['usertype'] = usertype

    payload = {
        'id': user.id,
        'username': user.username,
        'usertype': usertype,
    }
    if usertype == 'User':
        profile = UserRegistration.objects.filter(login=user).first()
        if profile:
            payload['profile'] = _serialize_user(profile)

    return _ok(payload, message='Logged in successfully.')


@csrf_exempt
def api_logout(request):
    if request.method != 'POST':
        return _error('Method not allowed.', status=405)
    auth_logout(request)
    request.session.flush()
    return _ok(message='Logged out successfully.')


def api_me(request):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    if 'userid' not in request.session:
        return _error('Authentication required.', status=401)

    usertype = request.session.get('usertype')
    if usertype == 'Admin':
        admin_user, err = _require_admin(request)
        if err:
            return err
        return _ok({'id': admin_user.id, 'username': admin_user.username, 'usertype': 'Admin'})

    profile, err = _require_user(request)
    if err:
        return err
    return _ok({'id': profile.login_id, 'username': profile.login.username, 'usertype': 'User', 'profile': _serialize_user(profile)})


# ==========================================
# 2. STUDENT DASHBOARD & PROFILE API
# ==========================================

def api_student_dashboard(request):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    completed_qs = ExamAttempt.objects.filter(user=user, status='completed')
    avg_score = completed_qs.aggregate(average=Avg('percentage'))['average'] or 0

    return _ok({
        'user': _serialize_user(user),
        'total_materials': StudyMaterial.objects.filter(user=user).count(),
        'total_topics': Topic.objects.filter(material__user=user).count(),
        'total_questions': Question.objects.filter(topic__material__user=user).count(),
        'total_exams': Exam.objects.filter(user=user).count(),
        'completed_exams': completed_qs.count(),
        'average_score': round(avg_score, 2),
        'unread_notifications': Notification.objects.filter(user=user, is_read=False).count(),
        'recent_attempts': [_serialize_attempt(a) for a in completed_qs.select_related('exam').order_by('-completed_at')[:5]],
        'recent_materials': [_serialize_material(m) for m in StudyMaterial.objects.filter(user=user).order_by('-uploaded_at')[:5]],
        'readiness': ml.predict_exam_readiness(user),
    })


@csrf_exempt
def api_student_profile(request):
    user, err = _require_user(request)
    if err:
        return err

    if request.method == 'GET':
        return _ok({'user': _serialize_user(user)})

    if request.method in ('PUT', 'PATCH', 'POST'):
        data, parse_err = _parse_body(request)
        if parse_err:
            return parse_err

        name = (data.get('name') or user.name).strip()
        email = (data.get('email') or user.email).strip()
        phone = (data.get('phone') if 'phone' in data else user.phone) or ''
        address = (data.get('address') if 'address' in data else user.address) or ''

        if not name or not email:
            return _error('Name and email are required.')
        try:
            validate_email(email)
        except ValidationError:
            return _error('Invalid email address.')

        if UserRegistration.objects.filter(email=email).exclude(id=user.id).exists():
            return _error('Email already exists.')
        if Login.objects.filter(email=email).exclude(id=user.login_id).exists():
            return _error('Email already exists.')

        user.name = name
        user.email = email
        user.phone = phone.strip()
        user.address = address.strip()
        if request.FILES.get('profile_image'):
            user.profile_image = request.FILES['profile_image']
        user.save()

        user.login.email = email
        user.login.save(update_fields=['email'])

        return _ok({'user': _serialize_user(user)}, message='Profile updated successfully.')

    return _error('Method not allowed.', status=405)


# ==========================================
# 3. STUDY MATERIALS & ML PROCESSING API
# ==========================================

@csrf_exempt
def api_materials(request):
    user, err = _require_user(request)
    if err:
        return err

    if request.method == 'GET':
        materials = StudyMaterial.objects.filter(user=user).annotate(
            total_topics=Count('topics')
        ).order_by('-uploaded_at')
        return _ok({'materials': [_serialize_material(m) for m in materials]})

    if request.method == 'POST':
        title = (request.POST.get('title') or '').strip()
        pdf_file = request.FILES.get('pdf_file')
        if not title or not pdf_file:
            return _error('Please provide a title and PDF file.')
        if not pdf_file.name.lower().endswith('.pdf'):
            return _error('Only PDF files are allowed.')

        material = StudyMaterial.objects.create(
            user=user,
            title=title,
            pdf_file=pdf_file,
            status='uploaded',
        )

        auto_process = str(request.POST.get('auto_process', 'false')).lower() in ('1', 'true', 'yes')
        if auto_process:
            try:
                result = ml.process_study_material(material)
                return _ok(
                    {
                        'material': _serialize_material(material),
                        'total_topics': result['total_topics'],
                        'questions_created': result['questions_created'],
                    },
                    status=201,
                    message='Study material uploaded and processed successfully.',
                )
            except Exception as exc:
                return _error(str(exc), status=422)

        return _ok({'material': _serialize_material(material)}, status=201, message='Study material uploaded successfully.')

    return _error('Method not allowed.', status=405)


@csrf_exempt
def api_material_detail(request, material_id):
    user, err = _require_user(request)
    if err:
        return err

    material = get_object_or_404(
        StudyMaterial.objects.annotate(total_topics=Count('topics')),
        id=material_id,
        user=user,
    )

    if request.method == 'GET':
        topics = Topic.objects.filter(material=material).annotate(
            total_questions=Count('questions')
        )
        return _ok({
            'material': _serialize_material(material),
            'topics': [_serialize_topic(t) for t in topics],
        })

    if request.method == 'DELETE':
        material.delete()
        return _ok(message='Study material deleted successfully.')

    return _error('Method not allowed.', status=405)


@csrf_exempt
def api_process_material(request, material_id):
    if request.method != 'POST':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    material = get_object_or_404(StudyMaterial, id=material_id, user=user)
    data, parse_err = _parse_body(request)
    if parse_err:
        return parse_err

    auto_topics = bool(data.get('auto_generate_topics', True))
    auto_questions = bool(data.get('auto_generate_questions', True))
    replace_existing = bool(data.get('replace_existing', False))
    raw_mcq = data.get('num_mcq', None)
    raw_short = data.get('num_short', None)
    try:
        num_mcq = None if raw_mcq in (None, '', 'max') else max(0, min(int(raw_mcq), 200))
        num_short = None if raw_short in (None, '', 'max') else max(0, min(int(raw_short), 200))
    except (TypeError, ValueError):
        return _error('num_mcq and num_short must be integers or "max".')

    try:
        result = ml.process_study_material(
            material,
            auto_generate_topics=auto_topics,
            auto_generate_questions=auto_questions,
            num_mcq=num_mcq,
            num_short=num_short,
            replace_existing=replace_existing,
        )
    except ValueError as exc:
        return _error(str(exc), status=422)
    except Exception:
        return _error('Unable to process the PDF file.', status=500)

    topics = Topic.objects.filter(material=material).annotate(total_questions=Count('questions'))
    return _ok(
        {
            'material': _serialize_material(material),
            'topics': [_serialize_topic(t) for t in topics],
            'questions_created': result['questions_created'],
        },
        message='Study material processed successfully.',
    )


# ==========================================
# 4. TOPICS & ML RESOURCE GENERATION API
# ==========================================

@csrf_exempt
def api_material_topics(request, material_id):
    user, err = _require_user(request)
    if err:
        return err

    material = get_object_or_404(StudyMaterial, id=material_id, user=user)

    if request.method == 'GET':
        topics = Topic.objects.filter(material=material).annotate(total_questions=Count('questions'))
        return _ok({'topics': [_serialize_topic(t) for t in topics]})

    if request.method == 'POST':
        if material.status != 'ready':
            return _error('Study material must be processed (ready) before adding topics.')
        data, parse_err = _parse_body(request)
        if parse_err:
            return parse_err

        title = (data.get('title') or '').strip()
        source_text = (data.get('source_text') or '').strip()
        summary = (data.get('summary') or '').strip()
        if not title:
            return _error('Topic title is required.')

        if not summary and source_text:
            summary = ml.generate_topic_summary(source_text)

        topic = Topic.objects.create(
            material=material,
            title=title,
            source_text=source_text,
            summary=summary,
        )
        return _ok({'topic': _serialize_topic(topic)}, status=201, message='Topic added successfully.')

    return _error('Method not allowed.', status=405)


@csrf_exempt
def api_topic_detail(request, topic_id):
    user, err = _require_user(request)
    if err:
        return err

    topic = get_object_or_404(
        Topic.objects.select_related('material'),
        id=topic_id,
        material__user=user,
    )

    if request.method == 'GET':
        questions = Question.objects.filter(topic=topic).order_by('-created_at')
        return _ok({
            'topic': _serialize_topic(topic),
            'questions': [_serialize_question(q) for q in questions],
        })

    if request.method in ('PUT', 'PATCH'):
        data, parse_err = _parse_body(request)
        if parse_err:
            return parse_err
        title = (data.get('title') or topic.title).strip()
        if not title:
            return _error('Topic title is required.')
        topic.title = title
        if 'summary' in data:
            topic.summary = data.get('summary') or ''
        if 'source_text' in data:
            topic.source_text = data.get('source_text') or ''
        topic.save()
        return _ok({'topic': _serialize_topic(topic)}, message='Topic updated successfully.')

    if request.method == 'DELETE':
        topic.delete()
        return _ok(message='Topic deleted successfully.')

    return _error('Method not allowed.', status=405)


@csrf_exempt
def api_topic_summarize(request, topic_id):
    if request.method != 'POST':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    topic = get_object_or_404(Topic, id=topic_id, material__user=user)
    data, parse_err = _parse_body(request)
    if parse_err:
        return parse_err

    try:
        max_sentences = int(data.get('max_sentences', 5))
    except (TypeError, ValueError):
        return _error('max_sentences must be an integer.')

    text = topic.source_text or topic.material.extracted_text
    if not text.strip():
        return _error('No source text available to summarize.')

    topic.summary = ml.generate_topic_summary(text, max_sentences=max(1, min(max_sentences, 15)))
    topic.save(update_fields=['summary'])
    return _ok({'topic': _serialize_topic(topic)}, message='Summary generated successfully.')


@csrf_exempt
def api_topic_generate_questions(request, topic_id):
    if request.method != 'POST':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    topic = get_object_or_404(Topic, id=topic_id, material__user=user)
    data, parse_err = _parse_body(request)
    if parse_err:
        return parse_err

    raw_mcq = data.get('num_mcq', None)
    raw_short = data.get('num_short', None)
    try:
        num_mcq = None if raw_mcq in (None, '', 'max') else max(0, min(int(raw_mcq), 200))
        num_short = None if raw_short in (None, '', 'max') else max(0, min(int(raw_short), 200))
    except (TypeError, ValueError):
        return _error('num_mcq and num_short must be integers or "max".')

    replace_existing = bool(data.get('replace_existing', False))
    created = ml.generate_questions_for_topic(
        topic,
        num_mcq=num_mcq,
        num_short=num_short,
        replace_existing=replace_existing,
    )
    return _ok(
        {
            'topic_id': topic.id,
            'questions_created': len(created),
            'questions': [_serialize_question(q) for q in created],
        },
        status=201,
        message=f'Generated {len(created)} questions.',
    )


# ==========================================
# 5. QUESTIONS API
# ==========================================

@csrf_exempt
def api_topic_questions(request, topic_id):
    user, err = _require_user(request)
    if err:
        return err

    topic = get_object_or_404(Topic, id=topic_id, material__user=user)

    if request.method == 'GET':
        qs = Question.objects.filter(topic=topic).order_by('-created_at')
        qtype = request.GET.get('question_type')
        if qtype in ('mcq', 'short'):
            qs = qs.filter(question_type=qtype)
        return _ok({'questions': [_serialize_question(q) for q in qs]})

    if request.method == 'POST':
        data, parse_err = _parse_body(request)
        if parse_err:
            return parse_err

        qtype = data.get('question_type')
        qtext = (data.get('question_text') or '').strip()
        correct = (data.get('correct_answer') or '').strip()
        if qtype not in ('mcq', 'short'):
            return _error('Invalid question type.')
        if not qtext or not correct:
            return _error('question_text and correct_answer are required.')

        opt_a = (data.get('option_a') or '').strip()
        opt_b = (data.get('option_b') or '').strip()
        opt_c = (data.get('option_c') or '').strip()
        opt_d = (data.get('option_d') or '').strip()
        if qtype == 'mcq':
            if not all([opt_a, opt_b, opt_c, opt_d]):
                return _error('All four options (option_a..option_d) are required for MCQ.')
            if correct.upper() not in ('A', 'B', 'C', 'D'):
                return _error('correct_answer must be A, B, C, or D for MCQ.')
            correct = correct.upper()

        q = Question.objects.create(
            topic=topic,
            question_type=qtype,
            question_text=qtext,
            option_a=opt_a,
            option_b=opt_b,
            option_c=opt_c,
            option_d=opt_d,
            correct_answer=correct,
            explanation=(data.get('explanation') or '').strip(),
        )
        return _ok({'question': _serialize_question(q)}, status=201, message='Question added successfully.')

    return _error('Method not allowed.', status=405)


@csrf_exempt
def api_question_delete(request, question_id):
    if request.method != 'DELETE':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    question = get_object_or_404(Question, id=question_id, topic__material__user=user)
    question.delete()
    return _ok(message='Question deleted successfully.')


# ==========================================
# 6. EXAMS & ATTEMPTS API
# ==========================================

@csrf_exempt
def api_exams(request):
    user, err = _require_user(request)
    if err:
        return err

    if request.method == 'GET':
        exams = Exam.objects.filter(user=user).prefetch_related('topics').annotate(
            total_attempts=Count('attempts')
        ).order_by('-created_at')
        return _ok({'exams': [_serialize_exam(e) for e in exams]})

    if request.method == 'POST':
        data, parse_err = _parse_body(request)
        if parse_err:
            return parse_err

        title = (data.get('title') or '').strip()
        material_id = data.get('material_id')
        topic_ids = data.get('topics') or []
        if not title or (not material_id and (not isinstance(topic_ids, list) or not topic_ids)):
            return _error('title and either material_id or a non-empty topics list are required.')

        try:
            question_count = int(data.get('question_count', 10))
            time_limit = int(data.get('time_limit_minutes', 30))
            if question_count <= 0 or time_limit <= 0:
                raise ValueError
        except (TypeError, ValueError):
            return _error('Invalid examination settings.')

        if material_id:
            material = get_object_or_404(StudyMaterial, id=material_id, user=user)
            if topic_ids:
                selected_topics = Topic.objects.filter(id__in=topic_ids, material=material)
            else:
                selected_topics = Topic.objects.filter(material=material, questions__question_type='mcq').distinct()
            if not selected_topics.exists():
                return _error('No topics with MCQ questions found for this material.')
        else:
            selected_topics = Topic.objects.filter(id__in=topic_ids, material__user=user)
            if selected_topics.count() != len(set(topic_ids)):
                return _error('Invalid topic selection.')

        available_count = Question.objects.filter(topic__in=selected_topics, question_type='mcq').count()
        if available_count < question_count:
            return _error(f'Only {available_count} MCQ questions are available.')

        exam = Exam.objects.create(
            user=user,
            title=title,
            question_count=question_count,
            time_limit_minutes=time_limit,
        )
        exam.topics.set(selected_topics)
        return _ok({'exam': _serialize_exam(exam)}, status=201, message='Examination created successfully.')

    return _error('Method not allowed.', status=405)


@csrf_exempt
def api_exam_detail(request, exam_id):
    user, err = _require_user(request)
    if err:
        return err

    exam = get_object_or_404(Exam.objects.prefetch_related('topics'), id=exam_id, user=user)

    if request.method == 'GET':
        attempts = ExamAttempt.objects.filter(exam=exam, user=user).order_by('-started_at')
        return _ok({
            'exam': _serialize_exam(exam),
            'attempts': [_serialize_attempt(a) for a in attempts],
        })

    if request.method == 'DELETE':
        if exam.attempts.filter(status='in_progress').exists():
            return _error('Cannot delete an exam with an ongoing attempt.')
        exam.delete()
        return _ok(message='Examination deleted successfully.')

    return _error('Method not allowed.', status=405)


@csrf_exempt
def api_start_exam(request, exam_id):
    if request.method != 'POST':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    exam = get_object_or_404(Exam, id=exam_id, user=user)
    existing = ExamAttempt.objects.filter(exam=exam, user=user, status='in_progress').first()
    if existing:
        q_ids = request.session.get(f'exam_{existing.id}_questions', [])
        questions = Question.objects.filter(id__in=q_ids)
        remaining = max(0, int((existing.started_at + timedelta(minutes=exam.time_limit_minutes) - timezone.now()).total_seconds()))
        return _ok({
            'attempt': _serialize_attempt(existing),
            'remaining_seconds': remaining,
            'questions': [_serialize_question(q, include_answer=False) for q in questions],
        }, message='Resuming examination in progress.')

    available = list(Question.objects.filter(topic__in=exam.topics.all(), question_type='mcq').distinct())
    if len(available) < exam.question_count:
        return _error('Not enough questions are available for this examination.')

    selected = random.sample(available, exam.question_count)
    attempt = ExamAttempt.objects.create(exam=exam, user=user, total_marks=exam.question_count)
    request.session[f'exam_{attempt.id}_questions'] = [q.id for q in selected]

    return _ok({
        'attempt': _serialize_attempt(attempt),
        'remaining_seconds': exam.time_limit_minutes * 60,
        'questions': [_serialize_question(q, include_answer=False) for q in selected],
    }, status=201, message='Examination started.')


def api_take_exam(request, attempt_id):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    attempt = get_object_or_404(
        ExamAttempt.objects.select_related('exam'),
        id=attempt_id,
        user=user,
        status='in_progress',
    )
    question_ids = request.session.get(f'exam_{attempt.id}_questions')
    if not question_ids:
        return _error('Examination session not found.', status=404)

    q_map = {
        q.id: q for q in Question.objects.filter(
            id__in=question_ids,
            topic__in=attempt.exam.topics.all(),
            question_type='mcq',
        ).select_related('topic')
    }
    ordered = [q_map[qid] for qid in question_ids if qid in q_map]
    remaining = max(0, int((attempt.started_at + timedelta(minutes=attempt.exam.time_limit_minutes) - timezone.now()).total_seconds()))

    return _ok({
        'attempt': _serialize_attempt(attempt),
        'remaining_seconds': remaining,
        'questions': [_serialize_question(q, include_answer=False) for q in ordered],
    })


@csrf_exempt
def api_submit_exam(request, attempt_id):
    if request.method != 'POST':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    attempt = get_object_or_404(ExamAttempt.objects.select_related('exam'), id=attempt_id, user=user, status='in_progress')
    question_ids = request.session.get(f'exam_{attempt.id}_questions')
    if not question_ids:
        return _error('Examination session not found.', status=404)

    data, parse_err = _parse_body(request)
    if parse_err:
        return parse_err

    raw_answers = data.get('answers') or {}
    if isinstance(raw_answers, list):
        answers_map = {str(item.get('question_id')): str(item.get('selected_answer', '')).strip().upper() for item in raw_answers if isinstance(item, dict)}
    elif isinstance(raw_answers, dict):
        answers_map = {str(k): str(v).strip().upper() for k, v in raw_answers.items()}
    else:
        return _error('answers must be an object mapping question_id to selected option.')

    q_map = {
        q.id: q for q in Question.objects.filter(
            id__in=question_ids,
            topic__in=attempt.exam.topics.all(),
            question_type='mcq',
        )
    }
    if len(q_map) != len(question_ids):
        return _error('Examination questions are unavailable.')

    score = 0
    with transaction.atomic():
        for qid in question_ids:
            question = q_map[qid]
            selected = answers_map.get(str(qid), '')
            is_correct = selected == question.correct_answer.strip().upper()
            if is_correct:
                score += 1
            ExamAnswer.objects.create(
                attempt=attempt,
                question=question,
                selected_answer=selected,
                is_correct=is_correct,
            )

        total_marks = len(question_ids)
        percentage = round((score / total_marks) * 100, 2) if total_marks else 0
        attempt.score = score
        attempt.total_marks = total_marks
        attempt.percentage = percentage
        attempt.status = 'completed'
        attempt.completed_at = timezone.now()
        attempt.save()

        ml.update_topic_performance(user, attempt)
        topic_ids = {q_map[qid].topic_id for qid in question_ids}
        feedback, revision_tips = ml.generate_attempt_feedback_and_tips(user, attempt, topic_ids=topic_ids)
        attempt.feedback = feedback
        attempt.revision_tips = revision_tips
        attempt.save(update_fields=['feedback', 'revision_tips'])

        Notification.objects.create(
            user=user,
            title='Examination Completed',
            message=f'You scored {score}/{total_marks} in {attempt.exam.title}.',
        )

    request.session.pop(f'exam_{attempt.id}_questions', None)
    return _ok({'attempt': _serialize_attempt(attempt)}, message='Examination submitted successfully.')


def api_exam_result(request, attempt_id):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    attempt = get_object_or_404(ExamAttempt.objects.select_related('exam'), id=attempt_id, user=user, status='completed')
    answers = ExamAnswer.objects.filter(attempt=attempt).select_related('question', 'question__topic')
    return _ok({
        'attempt': _serialize_attempt(attempt),
        'correct_count': answers.filter(is_correct=True).count(),
        'wrong_count': answers.filter(is_correct=False).count(),
        'answers': [
            {
                'question': _serialize_question(a.question, include_answer=True),
                'selected_answer': a.selected_answer,
                'is_correct': a.is_correct,
            }
            for a in answers
        ],
    })


def api_exam_history(request):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    attempts = ExamAttempt.objects.filter(user=user).select_related('exam').order_by('-started_at')
    return _ok({'attempts': [_serialize_attempt(a) for a in attempts]})


# ==========================================
# 7. PERFORMANCE & ML RECOMMENDATIONS API
# ==========================================

def api_user_performance(request):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    attempts = ExamAttempt.objects.filter(user=user, status='completed').select_related('exam').order_by('-completed_at')
    topic_perf = TopicPerformance.objects.filter(user=user).select_related('topic', 'topic__material').order_by('average_percentage')

    return _ok({
        'total_attempts': attempts.count(),
        'average_score': round(attempts.aggregate(average=Avg('percentage'))['average'] or 0, 2),
        'total_score': attempts.aggregate(highest=Sum('score'))['highest'] or 0,
        'attempts': [_serialize_attempt(a) for a in attempts],
        'topic_performance': [
            {
                'topic_id': tp.topic_id,
                'topic_title': tp.topic.title,
                'material_title': tp.topic.material.title,
                'attempts_count': tp.attempts_count,
                'correct_answers': tp.correct_answers,
                'total_answers': tp.total_answers,
                'average_percentage': tp.average_percentage,
                'last_studied_at': tp.last_studied_at.isoformat() if tp.last_studied_at else None,
            }
            for tp in topic_perf
        ],
        'readiness': ml.predict_exam_readiness(user),
    })


def api_revision_recommendations(request):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    recs = ml.get_revision_recommendations(user)
    return _ok({
        'recommendations': recs,
        'weak_topics': [r for r in recs if r['level'] == 'weak'],
        'moderate_topics': [r for r in recs if r['level'] == 'moderate'],
        'strong_topics': [r for r in recs if r['level'] == 'strong'],
        'readiness': ml.predict_exam_readiness(user),
    })


def api_topic_performance_detail(request, topic_id):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    topic = get_object_or_404(Topic, id=topic_id, material__user=user)
    perf = TopicPerformance.objects.filter(user=user, topic=topic).first()
    answers = ExamAnswer.objects.filter(
        attempt__user=user,
        question__topic=topic,
        attempt__status='completed',
    ).select_related('attempt', 'question').order_by('-attempt__completed_at')

    return _ok({
        'topic': _serialize_topic(topic),
        'performance': {
            'attempts_count': perf.attempts_count,
            'correct_answers': perf.correct_answers,
            'total_answers': perf.total_answers,
            'average_percentage': perf.average_percentage,
            'last_studied_at': perf.last_studied_at.isoformat() if perf.last_studied_at else None,
        } if perf else None,
        'answers': [
            {
                'attempt_id': a.attempt_id,
                'question_text': a.question.question_text,
                'selected_answer': a.selected_answer,
                'correct_answer': a.question.correct_answer,
                'is_correct': a.is_correct,
            }
            for a in answers
        ],
    })


# ==========================================
# 8. NOTIFICATIONS API
# ==========================================

def api_notifications(request):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    notifications = Notification.objects.filter(user=user).order_by('-created_at')
    return _ok({'notifications': [_serialize_notification(n) for n in notifications]})


@csrf_exempt
def api_mark_notification_read(request, notification_id):
    if request.method != 'POST':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    notification = get_object_or_404(Notification, id=notification_id, user=user)
    notification.is_read = True
    notification.save(update_fields=['is_read'])
    return _ok({'notification': _serialize_notification(notification)}, message='Notification marked as read.')


@csrf_exempt
def api_mark_all_notifications_read(request):
    if request.method != 'POST':
        return _error('Method not allowed.', status=405)
    user, err = _require_user(request)
    if err:
        return err

    updated = Notification.objects.filter(user=user, is_read=False).update(is_read=True)
    return _ok({'updated_count': updated}, message='All notifications marked as read.')


# ==========================================
# 9. ADMIN API
# ==========================================

def api_admin_dashboard(request):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    _, err = _require_admin(request)
    if err:
        return err

    return _ok({
        'total_users': UserRegistration.objects.count(),
        'pending_users': Login.objects.filter(user_type='User', is_active=False).count(),
        'active_users': Login.objects.filter(user_type='User', is_active=True).count(),
        'total_materials': StudyMaterial.objects.count(),
        'total_topics': Topic.objects.count(),
        'total_questions': Question.objects.count(),
        'total_exams': Exam.objects.count(),
        'total_attempts': ExamAttempt.objects.filter(status='completed').count(),
        'recent_users': [_serialize_user(u) for u in UserRegistration.objects.select_related('login').order_by('-created_at')[:5]],
        'recent_attempts': [_serialize_attempt(a) for a in ExamAttempt.objects.select_related('user', 'exam').order_by('-started_at')[:5]],
    })


def api_admin_pending_users(request):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    _, err = _require_admin(request)
    if err:
        return err

    users = UserRegistration.objects.filter(
        login__is_active=False,
        login__user_type='User',
    ).select_related('login').order_by('-created_at')
    return _ok({'users': [_serialize_user(u) for u in users]})


@csrf_exempt
def api_admin_approve_user(request, user_id):
    if request.method != 'POST':
        return _error('Method not allowed.', status=405)
    _, err = _require_admin(request)
    if err:
        return err

    user = get_object_or_404(UserRegistration.objects.select_related('login'), id=user_id)
    user.login.is_active = True
    user.login.save(update_fields=['is_active'])
    Notification.objects.create(
        user=user,
        title='Account Approved',
        message='Your ExamMind account has been approved. You can now log in.',
    )
    return _ok({'user': _serialize_user(user)}, message='Student account approved successfully.')


@csrf_exempt
def api_admin_reject_user(request, user_id):
    if request.method != 'POST':
        return _error('Method not allowed.', status=405)
    _, err = _require_admin(request)
    if err:
        return err

    user = get_object_or_404(UserRegistration.objects.select_related('login'), id=user_id, login__is_active=False)
    login_obj = user.login
    user.delete()
    login_obj.delete()
    return _ok(message='Registration rejected successfully.')


def api_admin_users(request):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    _, err = _require_admin(request)
    if err:
        return err

    users = UserRegistration.objects.select_related('login').annotate(
        total_materials=Count('study_materials', distinct=True),
        total_exams=Count('exams', distinct=True),
    ).order_by('-created_at')

    search = request.GET.get('search')
    if search:
        users = users.filter(
            Q(name__icontains=search)
            | Q(email__icontains=search)
            | Q(phone__icontains=search)
            | Q(login__username__icontains=search)
        )

    result = []
    for u in users:
        item = _serialize_user(u)
        item['total_materials'] = u.total_materials
        item['total_exams'] = u.total_exams
        result.append(item)
    return _ok({'users': result})


@csrf_exempt
def api_admin_toggle_user_status(request, user_id):
    if request.method != 'POST':
        return _error('Method not allowed.', status=405)
    _, err = _require_admin(request)
    if err:
        return err

    user = get_object_or_404(UserRegistration.objects.select_related('login'), id=user_id)
    user.login.is_active = not user.login.is_active
    user.login.save(update_fields=['is_active'])
    msg = 'Student account unblocked successfully.' if user.login.is_active else 'Student account blocked successfully.'
    return _ok({'user': _serialize_user(user)}, message=msg)


def api_admin_user_details(request, user_id):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    _, err = _require_admin(request)
    if err:
        return err

    user = get_object_or_404(UserRegistration.objects.select_related('login'), id=user_id)
    attempts = ExamAttempt.objects.filter(user=user).select_related('exam').order_by('-started_at')
    completed = attempts.filter(status='completed')

    return _ok({
        'student': _serialize_user(user),
        'total_materials': StudyMaterial.objects.filter(user=user).count(),
        'total_topics': Topic.objects.filter(material__user=user).count(),
        'total_exams': Exam.objects.filter(user=user).count(),
        'total_attempts': completed.count(),
        'average_score': round(completed.aggregate(average=Avg('percentage'))['average'] or 0, 2),
        'attempts': [_serialize_attempt(a) for a in attempts[:10]],
        'topic_performance': [
            {
                'topic_id': tp.topic_id,
                'topic_title': tp.topic.title,
                'average_percentage': tp.average_percentage,
                'attempts_count': tp.attempts_count,
            }
            for tp in TopicPerformance.objects.filter(user=user).select_related('topic')
        ],
    })


def api_admin_materials(request):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    _, err = _require_admin(request)
    if err:
        return err

    materials = StudyMaterial.objects.select_related('user').annotate(total_topics=Count('topics')).order_by('-uploaded_at')
    search = request.GET.get('search')
    if search:
        materials = materials.filter(Q(title__icontains=search) | Q(user__name__icontains=search))
    return _ok({'materials': [_serialize_material(m) for m in materials]})


def api_admin_attempts(request):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    _, err = _require_admin(request)
    if err:
        return err

    attempts = ExamAttempt.objects.select_related('user', 'exam').filter(status='completed').order_by('-completed_at')
    search = request.GET.get('search')
    if search:
        attempts = attempts.filter(Q(user__name__icontains=search) | Q(exam__title__icontains=search))
    return _ok({'attempts': [_serialize_attempt(a) for a in attempts]})


def api_admin_exam_result(request, attempt_id):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    _, err = _require_admin(request)
    if err:
        return err

    attempt = get_object_or_404(ExamAttempt.objects.select_related('user', 'exam'), id=attempt_id, status='completed')
    answers = ExamAnswer.objects.filter(attempt=attempt).select_related('question', 'question__topic')
    return _ok({
        'attempt': _serialize_attempt(attempt),
        'correct_count': answers.filter(is_correct=True).count(),
        'wrong_count': answers.filter(is_correct=False).count(),
        'answers': [
            {
                'question': _serialize_question(a.question, include_answer=True),
                'selected_answer': a.selected_answer,
                'is_correct': a.is_correct,
            }
            for a in answers
        ],
    })


def api_admin_topic_performance(request):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    _, err = _require_admin(request)
    if err:
        return err

    performances = TopicPerformance.objects.select_related('user', 'topic', 'topic__material').order_by('average_percentage')
    return _ok({
        'performances': [
            {
                'student_id': tp.user_id,
                'student_name': tp.user.name,
                'topic_id': tp.topic_id,
                'topic_title': tp.topic.title,
                'material_title': tp.topic.material.title,
                'attempts_count': tp.attempts_count,
                'correct_answers': tp.correct_answers,
                'total_answers': tp.total_answers,
                'average_percentage': tp.average_percentage,
            }
            for tp in performances
        ]
    })


def api_admin_notifications(request):
    if request.method != 'GET':
        return _error('Method not allowed.', status=405)
    _, err = _require_admin(request)
    if err:
        return err

    notifications = Notification.objects.select_related('user').order_by('-created_at')
    return _ok({'notifications': [_serialize_notification(n) for n in notifications]})
