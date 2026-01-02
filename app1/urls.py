from django.urls import path
from . import views


urlpatterns = [
    path('', views.login_view, name="login"),
    path('signup/', views.signup_view, name="signup"),
    path('profile/', views.profile_view, name='profile'),
    path('leave-form/', views.leave_form, name='leave_form'),
    path("leave-form/<int:leave_id>/", views.leave_form, name="update_leave"),
    path("dashboard/", views.dashboard_view, name="dashboard"),
    path('departmental-approvals/', views.departmental_approvals_view, name='departmental_approvals'),
    path('forgot-password/', views.forgot_password, name='forgot_password'),
    path('reset-password/<uidb64>/<token>/', views.reset_password, name='reset_password'),
    path('change-password/', views.change_password, name='change_password'),
    # urls.py
    path('logout/', views.logout_view, name='logout'), # or using Django's built-in LogoutView
    path("approve-leave/<int:leave_id>/", views.approve_leave, name="approve_leave"),
    path('reject-leave/<int:leave_id>/', views.reject_leave, name='reject_leave'),
    path('handle-rejection/<int:leave_id>/', views.handle_rejection, name='handle_rejection'),
    path('cancel-leave/<int:leave_id>/', views.cancel_leave, name='cancel_leave'),
    path('keep-alive/', views.keep_alive, name='keep_alive'),
    path('reports/', views.reports_view, name='reports'),
    path('department-reports/', views.department_reports, name='department_reports'),
    path('college-reports/', views.college_reports, name='college_reports'),
    path('forward-leave/<int:leave_id>/', views.forward_leave, name='forward_leave'),
    path('view-leave/<int:leave_id>/', views.view_leave_details, name='view_leave_details'),
    path('view-leave-documents/<int:leave_id>/', views.view_leave_documents, name='view_leave_documents'),
    path('reports/get-leave-details/<str:leave_type>/', views.get_leave_details, name='get_leave_details'),
    path('upload-profile-picture/', views.upload_profile_picture, name='upload_profile_picture'),

    # Add this to your urls.py
    path('mark-as-viewed/<int:leave_id>/', views.mark_as_viewed, name='mark_as_viewed'),



]