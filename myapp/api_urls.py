from django.urls import path

from . import api

urlpatterns = [
    # Auth
    path('auth/register', api.api_register, name='api_register'),
    path('auth/login', api.api_login, name='api_login'),
    path('auth/logout', api.api_logout, name='api_logout'),
    path('auth/me', api.api_me, name='api_me'),

    # Student Dashboard & Profile
    path('student/dashboard', api.api_student_dashboard, name='api_student_dashboard'),
    path('student/profile', api.api_student_profile, name='api_student_profile'),

    # Study Materials & ML Processing
    path('materials', api.api_materials, name='api_materials'),
    path('materials/<int:material_id>', api.api_material_detail, name='api_material_detail'),
    path('materials/<int:material_id>/process', api.api_process_material, name='api_process_material'),
    path('materials/<int:material_id>/topics', api.api_material_topics, name='api_material_topics'),

    # Topics & ML Generation
    path('topics/<int:topic_id>', api.api_topic_detail, name='api_topic_detail'),
    path('topics/<int:topic_id>/summarize', api.api_topic_summarize, name='api_topic_summarize'),
    path('topics/<int:topic_id>/generate-questions', api.api_topic_generate_questions, name='api_topic_generate_questions'),
    path('topics/<int:topic_id>/questions', api.api_topic_questions, name='api_topic_questions'),

    # Questions
    path('questions/<int:question_id>', api.api_question_delete, name='api_question_delete'),

    # Exams & Attempts
    path('exams', api.api_exams, name='api_exams'),
    path('exams/<int:exam_id>', api.api_exam_detail, name='api_exam_detail'),
    path('exams/<int:exam_id>/start', api.api_start_exam, name='api_start_exam'),
    path('attempts/history', api.api_exam_history, name='api_exam_history'),
    path('attempts/<int:attempt_id>', api.api_take_exam, name='api_take_exam'),
    path('attempts/<int:attempt_id>/submit', api.api_submit_exam, name='api_submit_exam'),
    path('attempts/<int:attempt_id>/result', api.api_exam_result, name='api_exam_result'),

    # Performance & ML Recommendations
    path('performance', api.api_user_performance, name='api_user_performance'),
    path('performance/recommendations', api.api_revision_recommendations, name='api_revision_recommendations'),
    path('performance/topics/<int:topic_id>', api.api_topic_performance_detail, name='api_topic_performance_detail'),

    # Notifications
    path('notifications', api.api_notifications, name='api_notifications'),
    path('notifications/read-all', api.api_mark_all_notifications_read, name='api_mark_all_notifications_read'),
    path('notifications/<int:notification_id>/read', api.api_mark_notification_read, name='api_mark_notification_read'),

    # Admin
    path('admin/dashboard', api.api_admin_dashboard, name='api_admin_dashboard'),
    path('admin/users/pending', api.api_admin_pending_users, name='api_admin_pending_users'),
    path('admin/users/<int:user_id>/approve', api.api_admin_approve_user, name='api_admin_approve_user'),
    path('admin/users/<int:user_id>/reject', api.api_admin_reject_user, name='api_admin_reject_user'),
    path('admin/users/<int:user_id>/toggle-status', api.api_admin_toggle_user_status, name='api_admin_toggle_user_status'),
    path('admin/users/<int:user_id>', api.api_admin_user_details, name='api_admin_user_details'),
    path('admin/users', api.api_admin_users, name='api_admin_users'),
    path('admin/materials', api.api_admin_materials, name='api_admin_materials'),
    path('admin/attempts', api.api_admin_attempts, name='api_admin_attempts'),
    path('admin/attempts/<int:attempt_id>', api.api_admin_exam_result, name='api_admin_exam_result'),
    path('admin/topic-performance', api.api_admin_topic_performance, name='api_admin_topic_performance'),
    path('admin/notifications', api.api_admin_notifications, name='api_admin_notifications'),
]
