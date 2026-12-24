from django.db import models
from django.contrib.auth.models import AbstractUser
from django.core.validators import MinValueValidator, MaxValueValidator


# ==========================================
# LOGIN
# ==========================================

class Login(AbstractUser):

    user_type = models.CharField(max_length=50, blank=True)

    # Do not store actual passwords in this field.
    view_pass = models.CharField(max_length=255, blank=True)

    def __str__(self):
        return self.username


# ==========================================
# USER PROFILE
# ==========================================

class UserRegistration(models.Model):

    login = models.OneToOneField(Login, on_delete=models.CASCADE, related_name='user_profile')
    name = models.CharField(max_length=100)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)
    profile_image = models.ImageField(upload_to='user_profiles/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name



# ==========================================
# STUDY MATERIAL (UPLOADED PDF)
# ==========================================

class StudyMaterial(models.Model):

    STATUS_CHOICES = [
        ('uploaded', 'Uploaded'),
        ('processing', 'Processing'),
        ('ready', 'Ready'),
        ('failed', 'Failed'),
    ]

    user = models.ForeignKey(UserRegistration, on_delete=models.CASCADE, related_name='study_materials')
    title = models.CharField(max_length=200)
    pdf_file = models.FileField(upload_to='study_materials/')
    extracted_text = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='uploaded')
    uploaded_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.title


# ==========================================
# TOPIC
# ==========================================

class Topic(models.Model):

    material = models.ForeignKey(StudyMaterial, on_delete=models.CASCADE, related_name='topics')
    title = models.CharField(max_length=200)
    summary = models.TextField(blank=True)
    source_text = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['title']

    def __str__(self):
        return self.title




# ==========================================
# QUESTION BANK
# ==========================================

class Question(models.Model):

    QUESTION_TYPE_CHOICES = [
        ('mcq', 'Multiple Choice'),
        ('short', 'Short Answer'),
    ]

    topic = models.ForeignKey(Topic, on_delete=models.CASCADE, related_name='questions')
    question_type = models.CharField(max_length=10, choices=QUESTION_TYPE_CHOICES, default='mcq')
    question_text = models.TextField()
    option_a = models.CharField(max_length=500, blank=True)
    option_b = models.CharField(max_length=500, blank=True)
    option_c = models.CharField(max_length=500, blank=True)
    option_d = models.CharField(max_length=500, blank=True)
    correct_answer = models.CharField(max_length=500)
    explanation = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.question_text[:100]


# ==========================================
# EXAM
# ==========================================

class Exam(models.Model):

    user = models.ForeignKey(UserRegistration, on_delete=models.CASCADE, related_name='exams')
    title = models.CharField(max_length=200)
    topics = models.ManyToManyField(Topic, related_name='exams')
    question_count = models.PositiveIntegerField(default=0)
    time_limit_minutes = models.PositiveIntegerField(default=30)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title


# ==========================================
# EXAM ATTEMPT / PERFORMANCE HISTORY
# ==========================================

class ExamAttempt(models.Model):

    STATUS_CHOICES = [
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
    ]

    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name='attempts')
    user = models.ForeignKey(UserRegistration, on_delete=models.CASCADE, related_name='exam_attempts')
    score = models.PositiveIntegerField(default=0)
    total_marks = models.PositiveIntegerField(default=0)
    percentage = models.FloatField(default=0, validators=[MinValueValidator(0), MaxValueValidator(100)])
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='in_progress')
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    feedback = models.TextField(blank=True)
    revision_tips = models.TextField(blank=True)

    def __str__(self):
        return f'{self.user.name} - {self.exam.title}'


# ==========================================
# ANSWERS GIVEN IN AN EXAM
# ==========================================

class ExamAnswer(models.Model):

    attempt = models.ForeignKey(ExamAttempt, on_delete=models.CASCADE, related_name='answers')
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='exam_answers')
    selected_answer = models.CharField(max_length=500, blank=True)
    is_correct = models.BooleanField(default=False)

    class Meta:
        unique_together = ('attempt', 'question')

    def __str__(self):
        return f'Answer for question {self.question_id}'



# ==========================================
# TOPIC PERFORMANCE / WEAK TOPIC TRACKING
# ==========================================

class TopicPerformance(models.Model):

    user = models.ForeignKey(UserRegistration, on_delete=models.CASCADE, related_name='topic_performance')
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE, related_name='student_performance')
    attempts_count = models.PositiveIntegerField(default=0)
    correct_answers = models.PositiveIntegerField(default=0)
    total_answers = models.PositiveIntegerField(default=0)
    average_percentage = models.FloatField(default=0, validators=[MinValueValidator(0), MaxValueValidator(100)])
    last_studied_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('user', 'topic')

    def __str__(self):
        return f'{self.user.name} - {self.topic.title}'


# ==========================================
# NOTIFICATION
# ==========================================

class Notification(models.Model):

    user = models.ForeignKey(UserRegistration, on_delete=models.CASCADE, related_name='notifications')
    title = models.CharField(max_length=200)
    message = models.TextField()
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title