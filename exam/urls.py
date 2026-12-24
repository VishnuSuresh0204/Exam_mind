"""
URL configuration for exam project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from myapp import views






urlpatterns = [

    # ==========================================
    # 1. GENERAL URLS
    # ==========================================

    path('', views.home, name='home'),
    path('login', views.login, name='login'),
    path('logout', views.logout, name='logout'),
    path('user_registration', views.user_registration, name='user_registration'),


    # ==========================================
    # 2. ADMIN DASHBOARD
    # ==========================================

    path('admin_home', views.admin_home, name='admin_home'),
    path('view_pending_users', views.view_pending_users, name='view_pending_users'),
    path('approve_user/<int:user_id>', views.approve_user, name='approve_user'),
    path('reject_user/<int:user_id>', views.reject_user, name='reject_user'),
    path('view_users', views.view_users, name='view_users'),
    path('toggle_user_status/<int:user_id>', views.toggle_user_status, name='toggle_user_status'),
    path('user_details/<int:user_id>', views.user_details, name='user_details'),


    # ==========================================
    # 3. USER PROFILE
    # ==========================================

    path('user_profile', views.user_profile, name='user_profile'),


    # ==========================================
    # 4. USER DASHBOARD
    # ==========================================

    path('user_home', views.user_home, name='user_home'),


    # ==========================================
    # 5. STUDY MATERIAL MANAGEMENT
    # ==========================================

    path('upload_material', views.upload_material, name='upload_material'),
    path('process_material/<int:material_id>', views.process_material, name='process_material'),
    path('material_details/<int:material_id>', views.material_details, name='material_details'),
    path('delete_material/<int:material_id>', views.delete_material, name='delete_material'),
    path('user_view_materials', views.user_view_materials, name='user_view_materials'),
    path('admin_view_materials', views.admin_view_materials, name='admin_view_materials'),


    # ==========================================
    # 6. TOPIC MANAGEMENT
    # ==========================================

    path('user_view_topics/<int:material_id>', views.user_view_topics, name='user_view_topics'),
    path('add_topic/<int:material_id>', views.add_topic, name='add_topic'),
    path('topic_details/<int:topic_id>', views.topic_details, name='topic_details'),
    path('update_topic/<int:topic_id>', views.update_topic, name='update_topic'),
    path('delete_topic/<int:topic_id>', views.delete_topic, name='delete_topic'),


    # ==========================================
    # 7. SUMMARY AND QUESTIONS
    # ==========================================

    path('view_summary/<int:topic_id>', views.view_summary, name='view_summary'),
    path('view_topic_questions/<int:topic_id>', views.view_topic_questions, name='view_topic_questions'),
    path('add_question/<int:topic_id>', views.add_question, name='add_question'),
    path('delete_question/<int:question_id>', views.delete_question, name='delete_question'),


    # ==========================================
    # 8. EXAM MANAGEMENT
    # ==========================================

    path('user_view_exams', views.user_view_exams, name='user_view_exams'),
    path('create_exam', views.create_exam, name='create_exam'),
    path('exam_details/<int:exam_id>', views.exam_details, name='exam_details'),
    path('start_exam/<int:exam_id>', views.start_exam, name='start_exam'),
    path('take_exam/<int:attempt_id>', views.take_exam, name='take_exam'),
    path('submit_exam/<int:attempt_id>', views.submit_exam, name='submit_exam'),
    path('exam_result/<int:attempt_id>', views.exam_result, name='exam_result'),
    path('exam_history', views.exam_history, name='exam_history'),
    path('delete_exam/<int:exam_id>', views.delete_exam, name='delete_exam'),


    # ==========================================
    # 9. PERFORMANCE AND REVISION
    # ==========================================

    path('user_performance', views.user_performance, name='user_performance'),
    path('revision_recommendations', views.revision_recommendations, name='revision_recommendations'),
    path('topic_performance_details/<int:topic_id>', views.topic_performance_details, name='topic_performance_details'),


    # ==========================================
    # 10. ADMIN PERFORMANCE MANAGEMENT
    # ==========================================

    path('admin_student_performance', views.admin_student_performance, name='admin_student_performance'),
    path('admin_view_attempts', views.admin_view_attempts, name='admin_view_attempts'),
    path('admin_exam_result/<int:attempt_id>', views.admin_exam_result, name='admin_exam_result'),
    path('admin_topic_performance', views.admin_topic_performance, name='admin_topic_performance'),


    # ==========================================
    # 11. NOTIFICATION MANAGEMENT
    # ==========================================

    path('user_notifications', views.user_notifications, name='user_notifications'),
    path('mark_notification_read/<int:notification_id>', views.mark_notification_read, name='mark_notification_read'),
    path('mark_all_notifications_read', views.mark_all_notifications_read, name='mark_all_notifications_read'),
    path('admin_view_notifications', views.admin_view_notifications, name='admin_view_notifications'),

    # ==========================================
    # 12. JSON REST API
    # ==========================================

    path('api/', include('myapp.api_urls')),

]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
