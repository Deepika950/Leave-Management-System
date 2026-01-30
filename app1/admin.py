from django.contrib import admin
from .models import UserDetail, LeaveRequest, ClassArrangement, LeaveDocument, UserProfile


# -----------------------
# UserDetail
# -----------------------
@admin.register(UserDetail)
class UserDetailAdmin(admin.ModelAdmin):
    list_display = ('userid', 'name', 'role', 'department', 'email')
    list_filter = ('role', 'department')
    search_fields = ('userid', 'name', 'email')


# -----------------------
# LeaveRequest (REGISTER ONLY ONCE)
# -----------------------
@admin.register(LeaveRequest)
class LeaveRequestAdmin(admin.ModelAdmin):
    list_display = (
        'user',
        'leave_type',
        'from_date',
        'to_date',
        'current_status',
        'hod_approved',
        'principal_approved'
    )
    list_filter = ('leave_type', 'current_status')
    search_fields = ('user__name', 'user__userid')

    def get_queryset(self, request):
        qs = super().get_queryset(request)

        # SUPER ADMIN → ALL
        if request.user.is_superuser:
            return qs

        # Match admin user email with UserDetail
        try:
            user_detail = UserDetail.objects.get(email=request.user.email)
        except UserDetail.DoesNotExist:
            return qs.none()

        # HOD → same department
        if user_detail.role.upper() == "HOD":
            return qs.filter(user__department=user_detail.department)

        # PRINCIPAL → all
        if user_detail.role.upper() == "PRINCIPAL":
            return qs

        return qs.none()


# -----------------------
# ClassArrangement
# -----------------------
@admin.register(ClassArrangement)
class ClassArrangementAdmin(admin.ModelAdmin):
    list_display = (
        'leave_request',
        'branch',
        'year',
        'section',
        'period',
        'subject',
        'covering_faculty'
    )


# -----------------------
# LeaveDocument
# -----------------------
@admin.register(LeaveDocument)
class LeaveDocumentAdmin(admin.ModelAdmin):
    list_display = ('leave_request', 'file_name', 'file_type', 'uploaded_at')


# -----------------------
# UserProfile
# -----------------------
@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ('user',)
