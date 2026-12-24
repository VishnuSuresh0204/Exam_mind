
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth import authenticate, login as auth_login, logout as auth_logout
from django.db import transaction
from django.db.models import Count, Avg, Sum, Q
from django.utils import timezone
from django.http import HttpResponse
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from datetime import timedelta
import random
import fitz

from .models import *


# ==========================================
# COMMON HELPER FUNCTIONS
# ==========================================

def check_admin(request):

    if 'userid' not in request.session:
        return False

    if request.session.get('usertype') != 'Admin':
        return False

    return True


def check_user(request):

    if 'userid' not in request.session:
        return False

    if request.session.get('usertype') != 'User':
        return False

    return True


def get_logged_user(request):

    return get_object_or_404(
        Login,
        id=request.session['userid'],
        is_active=True
    )


def get_user_profile(request):

    return get_object_or_404(
        UserRegistration,
        login_id=request.session['userid']
    )


# ==========================================
# 1. HOME
# ==========================================

def home(request):

    return render(request, 'home.html')


# ==========================================
# 2. LOGIN
# ==========================================

def login(request):

    if request.method == 'POST':

        username = request.POST.get('username')
        password = request.POST.get('password')

        user = authenticate(
            request,
            username=username,
            password=password
        )

        if user is not None:

            if not user.is_active:

                messages.error(
                    request,
                    'Your account is pending approval or has been blocked.'
                )

                return redirect('/login')

            auth_login(request, user)

            request.session['userid'] = user.id
            request.session['username'] = user.username

            if user.is_superuser or user.user_type == 'Admin':

                request.session['usertype'] = 'Admin'

                return redirect('/admin_home')

            elif user.user_type == 'User':

                request.session['usertype'] = 'User'

                return redirect('/user_home')

            else:

                auth_logout(request)
                request.session.flush()

                messages.error(request, 'Invalid user type.')

                return redirect('/login')

        else:

            messages.error(
                request,
                'Invalid username or password.'
            )

    return render(request, 'login.html')


# ==========================================
# 3. LOGOUT
# ==========================================

def logout(request):

    auth_logout(request)
    request.session.flush()

    return redirect('/')


# ==========================================
# 4. USER REGISTRATION
# ==========================================

def user_registration(request):

    if request.method == 'POST':

        name = request.POST.get('name')
        username = request.POST.get('username')
        email = request.POST.get('email')
        phone = request.POST.get('phone')
        address = request.POST.get('address')

        password = request.POST.get('password')
        confirm_password = request.POST.get('confirm_password')

        profile_image = request.FILES.get('profile_image')

        if not all([name, username, email, password, confirm_password]):

            messages.error(request, 'Please fill all required fields.')

            return redirect('/user_registration')

        try:

            validate_email(email)

        except ValidationError:

            messages.error(request, 'Invalid email address.')

            return redirect('/user_registration')

        if password != confirm_password:

            messages.error(request, 'Passwords do not match.')

            return redirect('/user_registration')

        if Login.objects.filter(username=username).exists():

            messages.error(request, 'Username already exists.')

            return redirect('/user_registration')

        if Login.objects.filter(email=email).exists():

            messages.error(request, 'Email already exists.')

            return redirect('/user_registration')

        if UserRegistration.objects.filter(email=email).exists():

            messages.error(request, 'Email already exists.')

            return redirect('/user_registration')

        with transaction.atomic():

            user = Login.objects.create_user(
                username=username,
                email=email,
                password=password,
                user_type='User',
                is_active=False
            )

            UserRegistration.objects.create(
                login=user,
                name=name,
                email=email,
                phone=phone,
                address=address,
                profile_image=profile_image
            )

        messages.success(
            request,
            'Registration completed. Please wait for admin approval.'
        )

        return redirect('/login')

    return render(request, 'user_registration.html')


# ==========================================
# 5. ADMIN DASHBOARD
# ==========================================

def admin_home(request):

    if not check_admin(request):
        return redirect('/login')

    context = {

        'total_users': UserRegistration.objects.count(),

        'pending_users': Login.objects.filter(
            user_type='User',
            is_active=False
        ).count(),

        'active_users': Login.objects.filter(
            user_type='User',
            is_active=True
        ).count(),

        'total_materials': StudyMaterial.objects.count(),

        'total_topics': Topic.objects.count(),

        'total_questions': Question.objects.count(),

        'total_exams': Exam.objects.count(),

        'total_attempts': ExamAttempt.objects.filter(
            status='completed'
        ).count(),

        'recent_users': UserRegistration.objects.select_related(
            'login'
        ).order_by('-created_at')[:5],

        'recent_attempts': ExamAttempt.objects.select_related(
            'user',
            'exam'
        ).order_by('-started_at')[:5]

    }

    return render(
        request,
        'ADMIN/home.html',
        context
    )


# ==========================================
# 6. USER DASHBOARD
# ==========================================

def user_home(request):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    context = {

        'user': user,

        'total_materials': StudyMaterial.objects.filter(
            user=user
        ).count(),

        'total_topics': Topic.objects.filter(
            material__user=user
        ).count(),

        'total_questions': Question.objects.filter(
            topic__material__user=user
        ).count(),

        'total_exams': Exam.objects.filter(
            user=user
        ).count(),

        'completed_exams': ExamAttempt.objects.filter(
            user=user,
            status='completed'
        ).count(),

        'average_score': ExamAttempt.objects.filter(
            user=user,
            status='completed'
        ).aggregate(
            average=Avg('percentage')
        )['average'] or 0,

        'recent_attempts': ExamAttempt.objects.filter(
            user=user,
            status='completed'
        ).select_related(
            'exam'
        ).order_by('-completed_at')[:5],

        'recent_materials': StudyMaterial.objects.filter(
            user=user
        ).order_by('-uploaded_at')[:5],

        'unread_notifications': Notification.objects.filter(
            user=user,
            is_read=False
        ).count()

    }

    return render(
        request,
        'USER/home.html',
        context
    )


# ==========================================
# 7. USER PROFILE
# ==========================================

def user_profile(request):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    if request.method == 'POST':

        name = request.POST.get('name')
        email = request.POST.get('email')
        phone = request.POST.get('phone')

        if not all([name, email]):

            messages.error(request, 'Please fill all required fields.')

            return redirect('/user_profile')

        try:

            validate_email(email)

        except ValidationError:

            messages.error(request, 'Invalid email address.')

            return redirect('/user_profile')

        if UserRegistration.objects.filter(
            email=email
        ).exclude(id=user.id).exists():

            messages.error(request, 'Email already exists.')

            return redirect('/user_profile')

        if Login.objects.filter(
            email=email
        ).exclude(id=user.login.id).exists():

            messages.error(request, 'Email already exists.')

            return redirect('/user_profile')

        user.name = name
        user.email = email
        user.phone = phone
        user.address = request.POST.get('address')

        if request.FILES.get('profile_image'):

            user.profile_image = request.FILES.get('profile_image')

        user.save()

        user.login.email = email
        user.login.save(update_fields=['email'])

        messages.success(request, 'Profile updated successfully.')

        return redirect('/user_profile')

    return render(
        request,
        'USER/profile.html',
        {'user': user}
    )


# ==========================================
# 8. VIEW PENDING REGISTRATIONS - ADMIN
# ==========================================

def view_pending_users(request):

    if not check_admin(request):
        return redirect('/login')

    users = UserRegistration.objects.filter(
        login__is_active=False,
        login__user_type='User'
    ).select_related(
        'login'
    ).order_by('-created_at')

    return render(
        request,
        'ADMIN/view_pending_users.html',
        {'users': users}
    )


# ==========================================
# 9. APPROVE USER - ADMIN
# ==========================================

def approve_user(request, user_id):

    if not check_admin(request):
        return redirect('/login')

    user = get_object_or_404(
        UserRegistration,
        id=user_id
    )

    if request.method == 'POST':

        user.login.is_active = True
        user.login.save(update_fields=['is_active'])

        Notification.objects.create(
            user=user,
            title='Account Approved',
            message='Your ExamMind account has been approved. You can now log in.'
        )

        messages.success(request, 'Student account approved successfully.')

    return redirect('/view_pending_users')


# ==========================================
# 10. REJECT USER - ADMIN
# ==========================================

def reject_user(request, user_id):

    if not check_admin(request):
        return redirect('/login')

    user = get_object_or_404(
        UserRegistration,
        id=user_id,
        login__is_active=False
    )

    if request.method == 'POST':

        user.delete()

        messages.success(request, 'Registration rejected successfully.')

    return redirect('/view_pending_users')


# ==========================================
# 11. VIEW ALL USERS - ADMIN
# ==========================================

def view_users(request):

    if not check_admin(request):
        return redirect('/login')

    users = UserRegistration.objects.select_related(
        'login'
    ).annotate(
        total_materials=Count('study_materials', distinct=True),
        total_exams=Count('exams', distinct=True)
    ).order_by('-created_at')

    search = request.GET.get('search')

    if search:

        users = users.filter(
            Q(name__icontains=search) |
            Q(email__icontains=search) |
            Q(phone__icontains=search) |
            Q(login__username__icontains=search)
        )

    return render(
        request,
        'ADMIN/view_users.html',
        {
            'users': users,
            'search': search
        }
    )


# ==========================================
# 12. BLOCK / UNBLOCK USER - ADMIN
# ==========================================

def toggle_user_status(request, user_id):

    if not check_admin(request):
        return redirect('/login')

    user = get_object_or_404(
        UserRegistration,
        id=user_id
    )

    if request.method == 'POST':

        user.login.is_active = not user.login.is_active

        user.login.save(update_fields=['is_active'])

        if user.login.is_active:

            messages.success(request, 'Student account unblocked successfully.')

        else:

            messages.success(request, 'Student account blocked successfully.')

    return redirect('/view_users')


# ==========================================
# 13. STUDENT DETAILS - ADMIN
# ==========================================

def user_details(request, user_id):

    if not check_admin(request):
        return redirect('/login')

    user = get_object_or_404(
        UserRegistration.objects.select_related('login'),
        id=user_id
    )

    attempts = ExamAttempt.objects.filter(
        user=user
    ).select_related(
        'exam'
    ).order_by('-started_at')

    context = {

        'student': user,

        'total_materials': StudyMaterial.objects.filter(
            user=user
        ).count(),

        'total_topics': Topic.objects.filter(
            material__user=user
        ).count(),

        'total_exams': Exam.objects.filter(
            user=user
        ).count(),

        'total_attempts': attempts.filter(
            status='completed'
        ).count(),

        'average_score': attempts.filter(
            status='completed'
        ).aggregate(
            average=Avg('percentage')
        )['average'] or 0,

        'attempts': attempts[:10],

        'topic_performance': TopicPerformance.objects.filter(
            user=user
        ).select_related('topic')

    }

    return render(
        request,
        'ADMIN/user_details.html',
        context
    )

# ==========================================
# 14. VIEW STUDY MATERIALS - USER
# ==========================================

def user_view_materials(request):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    materials = StudyMaterial.objects.filter(
        user=user
    ).annotate(
        total_topics=Count('topics')
    ).order_by('-uploaded_at')

    return render(
        request,
        'USER/view_materials.html',
        {'materials': materials}
    )


# ==========================================
# 15. UPLOAD STUDY MATERIAL - USER
# ==========================================

def upload_material(request):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    if request.method == 'POST':

        title = request.POST.get('title')
        pdf_file = request.FILES.get('pdf_file')

        if not title or not pdf_file:

            messages.error(request, 'Please provide a title and PDF file.')

            return redirect('/upload_material')

        if not pdf_file.name.lower().endswith('.pdf'):

            messages.error(request, 'Only PDF files are allowed.')

            return redirect('/upload_material')

        material = StudyMaterial.objects.create(
            user=user,
            title=title,
            pdf_file=pdf_file,
            status='uploaded'
        )

        messages.success(request, 'Study material uploaded successfully.')

        return redirect(f'/process_material/{material.id}')

    return render(
        request,
        'USER/upload_material.html'
    )


# ==========================================
# 16. PROCESS PDF - USER
# ==========================================

def process_material(request, material_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    material = get_object_or_404(
        StudyMaterial,
        id=material_id,
        user=user
    )

    if request.method == 'POST':

        try:

            material.status = 'processing'
            material.save(update_fields=['status'])

            document = fitz.open(material.pdf_file.path)

            extracted_text = ""

            for page in document:

                extracted_text += page.get_text() + "\n"

            document.close()

            if not extracted_text.strip():

                material.status = 'failed'
                material.save(update_fields=['status'])

                messages.error(
                    request,
                    'No readable text found in this PDF. It may be a scanned document.'
                )

                return redirect(f'/material_details/{material.id}')

            material.extracted_text = extracted_text
            material.status = 'ready'
            material.processed_at = timezone.now()

            material.save()

            messages.success(
                request,
                'PDF text extracted successfully.'
            )

        except Exception:

            material.status = 'failed'
            material.save(update_fields=['status'])

            messages.error(
                request,
                'Unable to process the PDF file.'
            )

        return redirect(f'/material_details/{material.id}')

    return render(
        request,
        'USER/process_material.html',
        {'material': material}
    )


# ==========================================
# 17. MATERIAL DETAILS - USER
# ==========================================

def material_details(request, material_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    material = get_object_or_404(
        StudyMaterial.objects.annotate(
            total_topics=Count('topics')
        ),
        id=material_id,
        user=user
    )

    topics = Topic.objects.filter(
        material=material
    ).annotate(
        total_questions=Count('questions')
    )

    return render(
        request,
        'USER/material_details.html',
        {
            'material': material,
            'topics': topics
        }
    )


# ==========================================
# 18. DELETE STUDY MATERIAL - USER
# ==========================================

def delete_material(request, material_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    material = get_object_or_404(
        StudyMaterial,
        id=material_id,
        user=user
    )

    if request.method == 'POST':

        material.delete()

        messages.success(request, 'Study material deleted successfully.')

    return redirect('/user_view_materials')


# ==========================================
# 19. VIEW ALL MATERIALS - ADMIN
# ==========================================

def admin_view_materials(request):

    if not check_admin(request):
        return redirect('/login')

    materials = StudyMaterial.objects.select_related(
        'user'
    ).annotate(
        total_topics=Count('topics')
    ).order_by('-uploaded_at')

    search = request.GET.get('search')

    if search:

        materials = materials.filter(
            Q(title__icontains=search) |
            Q(user__name__icontains=search)
        )

    return render(
        request,
        'ADMIN/view_materials.html',
        {
            'materials': materials,
            'search': search
        }
    )


# ==========================================
# 20. VIEW TOPICS - USER
# ==========================================

def user_view_topics(request, material_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    material = get_object_or_404(
        StudyMaterial,
        id=material_id,
        user=user
    )

    topics = Topic.objects.filter(
        material=material
    ).annotate(
        total_questions=Count('questions')
    ).order_by('title')

    return render(
        request,
        'USER/view_topics.html',
        {
            'material': material,
            'topics': topics
        }
    )


# ==========================================
# 21. ADD TOPIC - USER
# ==========================================

def add_topic(request, material_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    material = get_object_or_404(
        StudyMaterial,
        id=material_id,
        user=user,
        status='ready'
    )

    if request.method == 'POST':

        title = request.POST.get('title')
        source_text = request.POST.get('source_text')

        if not title:

            messages.error(request, 'Topic title is required.')

            return redirect(f'/add_topic/{material.id}')

        Topic.objects.create(
            material=material,
            title=title,
            source_text=source_text
        )

        messages.success(request, 'Topic added successfully.')

        return redirect(f'/user_view_topics/{material.id}')

    return render(
        request,
        'USER/add_topic.html',
        {'material': material}
    )


# ==========================================
# 22. TOPIC DETAILS - USER
# ==========================================

def topic_details(request, topic_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    topic = get_object_or_404(
        Topic.objects.select_related('material'),
        id=topic_id,
        material__user=user
    )

    questions = Question.objects.filter(
        topic=topic
    ).order_by('-created_at')

    return render(
        request,
        'USER/topic_details.html',
        {
            'topic': topic,
            'questions': questions
        }
    )


# ==========================================
# 23. UPDATE TOPIC - USER
# ==========================================

def update_topic(request, topic_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    topic = get_object_or_404(
        Topic,
        id=topic_id,
        material__user=user
    )

    if request.method == 'POST':

        title = request.POST.get('title')

        if not title:

            messages.error(request, 'Topic title is required.')

            return redirect(f'/update_topic/{topic.id}')

        topic.title = title
        topic.summary = request.POST.get('summary')
        topic.source_text = request.POST.get('source_text')

        topic.save()

        messages.success(request, 'Topic updated successfully.')

        return redirect(f'/topic_details/{topic.id}')

    return render(
        request,
        'USER/update_topic.html',
        {'topic': topic}
    )


# ==========================================
# 24. DELETE TOPIC - USER
# ==========================================

def delete_topic(request, topic_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    topic = get_object_or_404(
        Topic,
        id=topic_id,
        material__user=user
    )

    material_id = topic.material.id

    if request.method == 'POST':

        topic.delete()

        messages.success(request, 'Topic deleted successfully.')

    return redirect(f'/user_view_topics/{material_id}')


# ==========================================
# 25. VIEW GENERATED SUMMARY - USER
# ==========================================

def view_summary(request, topic_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    topic = get_object_or_404(
        Topic,
        id=topic_id,
        material__user=user
    )

    return render(
        request,
        'USER/view_summary.html',
        {'topic': topic}
    )


# ==========================================
# 26. VIEW QUESTIONS BY TOPIC - USER
# ==========================================

def view_topic_questions(request, topic_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    topic = get_object_or_404(
        Topic,
        id=topic_id,
        material__user=user
    )

    questions = Question.objects.filter(
        topic=topic
    ).order_by('-created_at')

    return render(
        request,
        'USER/view_topic_questions.html',
        {
            'topic': topic,
            'questions': questions
        }
    )


# ==========================================
# 27. ADD QUESTION - USER
# ==========================================

def add_question(request, topic_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    topic = get_object_or_404(
        Topic,
        id=topic_id,
        material__user=user
    )

    if request.method == 'POST':

        question_type = request.POST.get('question_type')
        question_text = request.POST.get('question_text')
        correct_answer = request.POST.get('correct_answer')

        if question_type not in ['mcq', 'short']:

            messages.error(request, 'Invalid question type.')

            return redirect(f'/add_question/{topic.id}')

        if not question_text or not correct_answer:

            messages.error(request, 'Please fill all required fields.')

            return redirect(f'/add_question/{topic.id}')

        option_a = request.POST.get('option_a', '').strip()
        option_b = request.POST.get('option_b', '').strip()
        option_c = request.POST.get('option_c', '').strip()
        option_d = request.POST.get('option_d', '').strip()

        if question_type == 'mcq':

            if not all([option_a, option_b, option_c, option_d]):

                messages.error(request, 'Please enter all four options.')

                return redirect(f'/add_question/{topic.id}')

            if correct_answer.upper() not in ['A', 'B', 'C', 'D']:

                messages.error(request, 'Correct answer must be A, B, C or D.')

                return redirect(f'/add_question/{topic.id}')

            correct_answer = correct_answer.upper()

        Question.objects.create(
            topic=topic,
            question_type=question_type,
            question_text=question_text,
            option_a=option_a,
            option_b=option_b,
            option_c=option_c,
            option_d=option_d,
            correct_answer=correct_answer,
            explanation=request.POST.get('explanation')
        )

        messages.success(request, 'Question added successfully.')

        return redirect(f'/view_topic_questions/{topic.id}')

    return render(
        request,
        'USER/add_question.html',
        {'topic': topic}
    )


# ==========================================
# 28. DELETE QUESTION - USER
# ==========================================

def delete_question(request, question_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    question = get_object_or_404(
        Question,
        id=question_id,
        topic__material__user=user
    )

    topic_id = question.topic.id

    if request.method == 'POST':

        question.delete()

        messages.success(request, 'Question deleted successfully.')

    return redirect(f'/view_topic_questions/{topic_id}')


# ==========================================
# 29. VIEW EXAMS - USER
# ==========================================

def user_view_exams(request):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    exams = Exam.objects.filter(
        user=user
    ).annotate(
        total_attempts=Count('attempts')
    ).order_by('-created_at')

    return render(
        request,
        'USER/view_exams.html',
        {'exams': exams}
    )


# ==========================================
# 30. CREATE EXAM - USER
# ==========================================

def create_exam(request):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    topics = Topic.objects.filter(
        material__user=user
    ).annotate(
        available_questions=Count(
            'questions',
            filter=Q(questions__question_type='mcq')
        )
    ).filter(
        available_questions__gt=0
    )

    if request.method == 'POST':

        title = request.POST.get('title')
        topic_ids = request.POST.getlist('topics')

        try:

            question_count = int(
                request.POST.get('question_count', 10)
            )

            time_limit = int(
                request.POST.get('time_limit_minutes', 30)
            )

            if question_count <= 0 or time_limit <= 0:
                raise ValueError

        except (ValueError, TypeError):

            messages.error(request, 'Invalid examination settings.')

            return redirect('/create_exam')

        if not title or not topic_ids:

            messages.error(request, 'Please enter an exam title and select topics.')

            return redirect('/create_exam')

        selected_topics = Topic.objects.filter(
            id__in=topic_ids,
            material__user=user
        )

        if selected_topics.count() != len(set(topic_ids)):

            messages.error(request, 'Invalid topic selection.')

            return redirect('/create_exam')

        available_count = Question.objects.filter(
            topic__in=selected_topics,
            question_type='mcq'
        ).count()

        if available_count < question_count:

            messages.error(
                request,
                f'Only {available_count} MCQ questions are available.'
            )

            return redirect('/create_exam')

        exam = Exam.objects.create(
            user=user,
            title=title,
            question_count=question_count,
            time_limit_minutes=time_limit
        )

        exam.topics.set(selected_topics)

        messages.success(request, 'Examination created successfully.')

        return redirect('/user_view_exams')

    return render(
        request,
        'USER/create_exam.html',
        {'topics': topics}
    )


# ==========================================
# 31. EXAM DETAILS - USER
# ==========================================

def exam_details(request, exam_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    exam = get_object_or_404(
        Exam,
        id=exam_id,
        user=user
    )

    attempts = ExamAttempt.objects.filter(
        exam=exam,
        user=user
    ).order_by('-started_at')

    return render(
        request,
        'USER/exam_details.html',
        {
            'exam': exam,
            'attempts': attempts
        }
    )


# ==========================================
# 32. START EXAM - USER
# ==========================================

def start_exam(request, exam_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    exam = get_object_or_404(
        Exam,
        id=exam_id,
        user=user
    )

    if request.method == 'POST':

        existing_attempt = ExamAttempt.objects.filter(
            exam=exam,
            user=user,
            status='in_progress'
        ).first()

        if existing_attempt:

            messages.error(
                request,
                'You already have an examination in progress.'
            )

            return redirect(f'/take_exam/{existing_attempt.id}')

        available_questions = list(
            Question.objects.filter(
                topic__in=exam.topics.all(),
                question_type='mcq'
            ).distinct()
        )

        if len(available_questions) < exam.question_count:

            messages.error(
                request,
                'Not enough questions are available for this examination.'
            )

            return redirect(f'/exam_details/{exam.id}')

        selected_questions = random.sample(
            available_questions,
            exam.question_count
        )

        attempt = ExamAttempt.objects.create(
            exam=exam,
            user=user,
            total_marks=exam.question_count
        )

        request.session[f'exam_{attempt.id}_questions'] = [
            question.id for question in selected_questions
        ]

        return redirect(f'/take_exam/{attempt.id}')

    return render(
        request,
        'USER/start_exam.html',
        {'exam': exam}
    )


# ==========================================
# 33. TAKE EXAM - USER
# ==========================================

def take_exam(request, attempt_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    attempt = get_object_or_404(
        ExamAttempt.objects.select_related('exam'),
        id=attempt_id,
        user=user,
        status='in_progress'
    )

    question_ids = request.session.get(
        f'exam_{attempt.id}_questions'
    )

    if not question_ids:

        messages.error(
            request,
            'Examination session not found. Please contact the administrator.'
        )

        return redirect('/user_view_exams')

    questions = Question.objects.filter(
        id__in=question_ids,
        topic__in=attempt.exam.topics.all(),
        question_type='mcq'
    )

    question_map = {
        question.id: question for question in questions
    }

    ordered_questions = [
        question_map[qid]
        for qid in question_ids
        if qid in question_map
    ]

    if len(ordered_questions) != len(question_ids):

        messages.error(request, 'Examination questions are unavailable.')

        return redirect('/user_view_exams')

    if request.method == 'POST':

        return redirect(f'/submit_exam/{attempt.id}')

    remaining_time = (
        attempt.started_at +
        timedelta(minutes=attempt.exam.time_limit_minutes)
        - timezone.now()
    )

    remaining_seconds = max(
        0,
        int(remaining_time.total_seconds())
    )

    return render(
        request,
        'USER/take_exam.html',
        {
            'attempt': attempt,
            'exam': attempt.exam,
            'questions': ordered_questions,
            'remaining_seconds': remaining_seconds
        }
    )


# ==========================================
# 34. SUBMIT EXAM - USER
# ==========================================

def submit_exam(request, attempt_id):

    if not check_user(request):
        return redirect('/login')

    if request.method != 'POST':
        return redirect(f'/take_exam/{attempt_id}')

    user = get_user_profile(request)

    attempt = get_object_or_404(
        ExamAttempt,
        id=attempt_id,
        user=user,
        status='in_progress'
    )

    question_ids = request.session.get(
        f'exam_{attempt.id}_questions'
    )

    if not question_ids:

        messages.error(request, 'Examination session not found.')

        return redirect('/user_view_exams')

    questions = Question.objects.filter(
        id__in=question_ids,
        topic__in=attempt.exam.topics.all(),
        question_type='mcq'
    )

    question_map = {
        question.id: question for question in questions
    }

    if len(question_map) != len(question_ids):

        messages.error(request, 'Examination questions are unavailable.')

        return redirect('/user_view_exams')

    score = 0

    with transaction.atomic():

        for question_id in question_ids:

            question = question_map[question_id]

            selected_answer = request.POST.get(
                f'answer_{question.id}',
                ''
            ).strip().upper()

            is_correct = (
                selected_answer == question.correct_answer.strip().upper()
            )

            if is_correct:
                score += 1

            ExamAnswer.objects.create(
                attempt=attempt,
                question=question,
                selected_answer=selected_answer,
                is_correct=is_correct
            )

        total_marks = len(question_ids)

        percentage = (
            (score / total_marks) * 100
        ) if total_marks else 0

        attempt.score = score
        attempt.total_marks = total_marks
        attempt.percentage = round(percentage, 2)
        attempt.status = 'completed'
        attempt.completed_at = timezone.now()

        if percentage >= 80:

            attempt.feedback = 'Excellent performance! Keep practising.'

        elif percentage >= 50:

            attempt.feedback = 'Good effort. Revise the topics where you made mistakes.'

        else:

            attempt.feedback = 'You need more practice. Review your study materials.'

        attempt.save()

        # Update topic-wise performance

        topic_ids = set(
            question_map[qid].topic_id
            for qid in question_ids
        )

        for topic_id in topic_ids:

            topic = Topic.objects.get(id=topic_id)

            topic_answers = ExamAnswer.objects.filter(
                attempt=attempt,
                question__topic=topic
            )

            total_answers = topic_answers.count()

            correct_answers = topic_answers.filter(
                is_correct=True
            ).count()

            topic_percentage = (
                (correct_answers / total_answers) * 100
            ) if total_answers else 0

            performance, created = TopicPerformance.objects.get_or_create(
                user=user,
                topic=topic
            )

            performance.attempts_count += 1
            performance.total_answers += total_answers
            performance.correct_answers += correct_answers

            performance.average_percentage = round(
                (
                    performance.correct_answers /
                    performance.total_answers
                ) * 100,
                2
            ) if performance.total_answers else 0

            performance.last_studied_at = timezone.now()

            performance.save()

        # Generate revision tips

        weak_topics = TopicPerformance.objects.filter(
            user=user,
            topic_id__in=topic_ids,
            average_percentage__lt=50
        ).select_related('topic')

        if weak_topics.exists():

            attempt.revision_tips = (
                'Revise these topics: ' +
                ', '.join(
                    topic.topic.title for topic in weak_topics
                )
            )

        else:

            attempt.revision_tips = (
                'No major weak topics identified. Continue practising.'
            )

        attempt.save(update_fields=['revision_tips'])

        Notification.objects.create(
            user=user,
            title='Examination Completed',
            message=f'You scored {score}/{total_marks} in {attempt.exam.title}.'
        )

    # Clear examination session

    request.session.pop(
        f'exam_{attempt.id}_questions',
        None
    )

    messages.success(request, 'Examination submitted successfully.')

    return redirect(f'/exam_result/{attempt.id}')


# ==========================================
# 35. EXAM RESULT - USER
# ==========================================

def exam_result(request, attempt_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    attempt = get_object_or_404(
        ExamAttempt.objects.select_related('exam'),
        id=attempt_id,
        user=user,
        status='completed'
    )

    answers = ExamAnswer.objects.filter(
        attempt=attempt
    ).select_related(
        'question',
        'question__topic'
    )

    context = {

        'attempt': attempt,

        'exam': attempt.exam,

        'answers': answers,

        'correct_count': answers.filter(
            is_correct=True
        ).count(),

        'wrong_count': answers.filter(
            is_correct=False
        ).count()

    }

    return render(
        request,
        'USER/exam_result.html',
        context
    )


# ==========================================
# 36. EXAM HISTORY - USER
# ==========================================

def exam_history(request):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    attempts = ExamAttempt.objects.filter(
        user=user
    ).select_related(
        'exam'
    ).order_by('-started_at')

    return render(
        request,
        'USER/exam_history.html',
        {'attempts': attempts}
    )


# ==========================================
# 37. DELETE EXAM - USER
# ==========================================

def delete_exam(request, exam_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    exam = get_object_or_404(
        Exam,
        id=exam_id,
        user=user
    )

    if request.method == 'POST':

        if exam.attempts.filter(status='in_progress').exists():

            messages.error(
                request,
                'Cannot delete an exam with an ongoing attempt.'
            )

            return redirect('/user_view_exams')

        exam.delete()

        messages.success(request, 'Examination deleted successfully.')

    return redirect('/user_view_exams')



# ==========================================
# 38. STUDENT PERFORMANCE - USER
# ==========================================

def user_performance(request):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    attempts = ExamAttempt.objects.filter(
        user=user,
        status='completed'
    ).select_related(
        'exam'
    ).order_by('-completed_at')

    topic_performance = TopicPerformance.objects.filter(
        user=user
    ).select_related(
        'topic',
        'topic__material'
    ).order_by('average_percentage')

    context = {

        'user': user,

        'attempts': attempts,

        'topic_performance': topic_performance,

        'total_attempts': attempts.count(),

        'average_score': attempts.aggregate(
            average=Avg('percentage')
        )['average'] or 0,

        'highest_score': attempts.aggregate(
            highest=Sum('score')
        )['highest'] or 0,

        'weak_topics': topic_performance.filter(
            average_percentage__lt=50
        ),

        'strong_topics': topic_performance.filter(
            average_percentage__gte=75
        )

    }

    return render(
        request,
        'USER/performance.html',
        context
    )


# ==========================================
# 39. REVISION RECOMMENDATIONS - USER
# ==========================================

def revision_recommendations(request):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    weak_topics = TopicPerformance.objects.filter(
        user=user,
        average_percentage__lt=60
    ).select_related(
        'topic',
        'topic__material'
    ).order_by('average_percentage')

    moderate_topics = TopicPerformance.objects.filter(
        user=user,
        average_percentage__gte=60,
        average_percentage__lt=75
    ).select_related(
        'topic',
        'topic__material'
    ).order_by('average_percentage')

    strong_topics = TopicPerformance.objects.filter(
        user=user,
        average_percentage__gte=75
    ).select_related(
        'topic',
        'topic__material'
    ).order_by('-average_percentage')

    context = {

        'weak_topics': weak_topics,

        'moderate_topics': moderate_topics,

        'strong_topics': strong_topics,

        'total_weak_topics': weak_topics.count(),

        'total_moderate_topics': moderate_topics.count(),

        'total_strong_topics': strong_topics.count()

    }

    return render(
        request,
        'USER/revision_recommendations.html',
        context
    )


# ==========================================
# 40. TOPIC PERFORMANCE DETAILS - USER
# ==========================================

def topic_performance_details(request, topic_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    topic = get_object_or_404(
        Topic,
        id=topic_id,
        material__user=user
    )

    performance = TopicPerformance.objects.filter(
        user=user,
        topic=topic
    ).first()

    answers = ExamAnswer.objects.filter(
        attempt__user=user,
        question__topic=topic,
        attempt__status='completed'
    ).select_related(
        'attempt',
        'question'
    ).order_by('-attempt__completed_at')

    return render(
        request,
        'USER/topic_performance_details.html',
        {
            'topic': topic,
            'performance': performance,
            'answers': answers
        }
    )


# ==========================================
# 41. ADMIN STUDENT PERFORMANCE
# ==========================================

def admin_student_performance(request):

    if not check_admin(request):
        return redirect('/login')

    students = UserRegistration.objects.select_related(
        'login'
    ).annotate(
        total_attempts=Count(
            'exam_attempts',
            filter=Q(exam_attempts__status='completed'),
            distinct=True
        ),
        average_score=Avg(
            'exam_attempts__percentage',
            filter=Q(exam_attempts__status='completed')
        )
    ).order_by('-created_at')

    search = request.GET.get('search')

    if search:

        students = students.filter(
            Q(name__icontains=search) |
            Q(email__icontains=search)
        )

    return render(
        request,
        'ADMIN/student_performance.html',
        {
            'students': students,
            'search': search
        }
    )


# ==========================================
# 42. ADMIN VIEW EXAM ATTEMPTS
# ==========================================

def admin_view_attempts(request):

    if not check_admin(request):
        return redirect('/login')

    attempts = ExamAttempt.objects.select_related(
        'user',
        'exam'
    ).filter(
        status='completed'
    ).order_by('-completed_at')

    search = request.GET.get('search')

    if search:

        attempts = attempts.filter(
            Q(user__name__icontains=search) |
            Q(exam__title__icontains=search)
        )

    return render(
        request,
        'ADMIN/view_attempts.html',
        {
            'attempts': attempts,
            'search': search
        }
    )


# ==========================================
# 43. ADMIN VIEW EXAM RESULT
# ==========================================

def admin_exam_result(request, attempt_id):

    if not check_admin(request):
        return redirect('/login')

    attempt = get_object_or_404(
        ExamAttempt.objects.select_related(
            'user',
            'exam'
        ),
        id=attempt_id,
        status='completed'
    )

    answers = ExamAnswer.objects.filter(
        attempt=attempt
    ).select_related(
        'question',
        'question__topic'
    )

    context = {

        'attempt': attempt,

        'answers': answers,

        'correct_count': answers.filter(
            is_correct=True
        ).count(),

        'wrong_count': answers.filter(
            is_correct=False
        ).count()

    }

    return render(
        request,
        'ADMIN/exam_result.html',
        context
    )


# ==========================================
# 44. ADMIN VIEW TOPIC PERFORMANCE
# ==========================================

def admin_topic_performance(request):

    if not check_admin(request):
        return redirect('/login')

    performances = TopicPerformance.objects.select_related(
        'user',
        'topic',
        'topic__material'
    ).order_by('average_percentage')

    return render(
        request,
        'ADMIN/topic_performance.html',
        {'performances': performances}
    )


# ==========================================
# 45. VIEW NOTIFICATIONS - USER
# ==========================================

def user_notifications(request):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    notifications = Notification.objects.filter(
        user=user
    ).order_by('-created_at')

    return render(
        request,
        'USER/notifications.html',
        {'notifications': notifications}
    )


# ==========================================
# 46. MARK NOTIFICATION AS READ - USER
# ==========================================

def mark_notification_read(request, notification_id):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    notification = get_object_or_404(
        Notification,
        id=notification_id,
        user=user
    )

    if request.method == 'POST':

        notification.is_read = True

        notification.save(update_fields=['is_read'])

        messages.success(
            request,
            'Notification marked as read.'
        )

    return redirect('/user_notifications')


# ==========================================
# 47. MARK ALL NOTIFICATIONS AS READ - USER
# ==========================================

def mark_all_notifications_read(request):

    if not check_user(request):
        return redirect('/login')

    user = get_user_profile(request)

    if request.method == 'POST':

        Notification.objects.filter(
            user=user,
            is_read=False
        ).update(is_read=True)

        messages.success(
            request,
            'All notifications marked as read.'
        )

    return redirect('/user_notifications')


# ==========================================
# 48. ADMIN VIEW ALL NOTIFICATIONS
# ==========================================

def admin_view_notifications(request):

    if not check_admin(request):
        return redirect('/login')

    notifications = Notification.objects.select_related(
        'user'
    ).order_by('-created_at')

    return render(
        request,
        'ADMIN/view_notifications.html',
        {'notifications': notifications}
    )
