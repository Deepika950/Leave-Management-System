from django.http import HttpResponse, HttpResponseBadRequest
from .models import UserDetail,LeaveRequest,ClassArrangement,LeaveDocument,UserDeletionLog,Department,Designation,LeaveType
from django.contrib.auth.hashers import make_password,check_password
from django.core.mail import send_mail
from django.core.mail import EmailMultiAlternatives
from django.urls import reverse
from django.utils.http import urlsafe_base64_encode,urlsafe_base64_decode
from django.utils.encoding import force_bytes
from django.template.loader import render_to_string
from django.conf import settings
from .utils import token_generator
from .forms import CustomPasswordChangeForm  # 👈 Import the form
from django.contrib.auth import logout
from django.http import JsonResponse
from django.db import IntegrityError
from django.db.models import Sum, Q  # Make sure this is imported
from django.shortcuts import render, redirect, get_object_or_404
from django.core.exceptions import ValidationError
from django.utils.dateparse import parse_date
from django.utils import timezone
from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect
from django.contrib import messages
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
import logging
from django.db.models import Q, Count, Sum
from django.db.models.functions import ExtractYear
from datetime import datetime, timedelta,date
import random
import secrets
import json
import os
import pytz
from django.core.serializers.json import DjangoJSONEncoder
from django.db.models.functions import TruncMonth, ExtractYear
from django.db.models import F
from django.db import transaction
import pandas as pd
def validate_leave_application(user, leave_type_obj, from_date, to_date, no_of_days_applied):
    """
    Validate leave application based on leave type conditions
    Returns: (is_valid, error_message)
    """
    errors = []
    today = date.today()
    
    # 1. Check past dates
    if not leave_type_obj.allow_past_dates and from_date < today:
        errors.append(f"This leave type cannot be applied for past dates.")
    
    if leave_type_obj.allow_past_dates and leave_type_obj.past_days_allowed > 0:
        oldest_allowed = today - timedelta(days=leave_type_obj.past_days_allowed)
        if from_date < oldest_allowed:
            errors.append(f"Can only be applied for dates from {oldest_allowed} to {today}.")
    
    # 2. Check future dates
    if not leave_type_obj.allow_future_dates and from_date > today:
        errors.append(f"This leave type cannot be applied for future dates.")
    
    if leave_type_obj.allow_future_dates and leave_type_obj.future_days_allowed > 0:
        farthest_allowed = today + timedelta(days=leave_type_obj.future_days_allowed)
        if to_date > farthest_allowed:
            errors.append(f"Cannot apply beyond {farthest_allowed}.")
    
    # 3. Check duration limits
    if no_of_days_applied < leave_type_obj.min_days_per_application:
        errors.append(f"Minimum {leave_type_obj.min_days_per_application} day(s) required.")
    
    if leave_type_obj.max_days_per_application > 0:
        if no_of_days_applied > leave_type_obj.max_days_per_application:
            errors.append(f"Maximum {leave_type_obj.max_days_per_application} day(s) allowed per application.")
    
    # 4. Check consecutive days limit
    if leave_type_obj.consecutive_days_limit > 0:
        if no_of_days_applied > leave_type_obj.consecutive_days_limit:
            errors.append(f"Maximum {leave_type_obj.consecutive_days_limit} consecutive days allowed.")
    
    # 5. Check Sunday restrictions
    if leave_type_obj.cannot_start_sunday and from_date.weekday() == 6:
        errors.append("Leave cannot start on Sunday.")
    
    if leave_type_obj.cannot_end_sunday and to_date.weekday() == 6:
        errors.append("Leave cannot end on Sunday.")
    
    # 6. Check gender restriction
    if leave_type_obj.gender_specific != 'any':
        if leave_type_obj.gender_specific == 'male' and user.gender != 'Male':
            errors.append("This leave type is for male employees only.")
        elif leave_type_obj.gender_specific == 'female' and user.gender != 'Female':
            errors.append("This leave type is for female employees only.")
    
    # 7. Check annual limit (if applicable)
    if leave_type_obj.has_annual_limit and leave_type_obj.annual_limit_days > 0:
        # Get leaves this year for this user and leave type
        current_year = today.year
        year_leaves = LeaveRequest.objects.filter(
            user=user,
            leave_type=leave_type_obj.code,
            from_date__year=current_year,
            current_status__in=['approved', 'auto_approved']
        ).aggregate(total=Sum('no_of_days'))['total'] or 0
        
        if (year_leaves + no_of_days_applied) > leave_type_obj.annual_limit_days:
            remaining = leave_type_obj.annual_limit_days - year_leaves
            errors.append(f"Annual limit exceeded. Only {remaining} day(s) remaining this year.")
    
    return len(errors) == 0, errors
def change_password(request):
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in to change your password.")
        return redirect("login")

    try:
        user = UserDetail.objects.get(userid=userid)
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("login")

    if request.method == 'POST':
        form = CustomPasswordChangeForm(request.POST)
        if form.is_valid():
            new_password = form.cleaned_data['new_password'].strip()
            confirm_password = form.cleaned_data['confirm_password'].strip()

            if new_password != confirm_password:
                messages.error(request, "Passwords do not match.")
            else:
                user.password = make_password(new_password)
                user.save()
                messages.success(request, "Password updated successfully.")
                return redirect("dashboard")
    else:
        form = CustomPasswordChangeForm()

    return render(request, 'change_password.html', {'form': form})

# SIMPLE LOGIN VIEW - MINIMAL VERSION
def index_view(request):
    if request.method == "POST":
        userid = request.POST.get("userid", "").strip()
        password = request.POST.get("password", "").strip()
        
        print(f"LOGIN: userid='{userid}'")
        
        try:
            user = UserDetail.objects.get(userid=userid)
            
            if check_password(password, user.password):
                request.session["userid"] = user.userid
                request.session["name"] = user.name
                request.session["role"] = user.role
                
                messages.success(request, f"Welcome, {user.name}!")
                # ✅ CHECK IF EMAIL IS EMPTY/NONE
                # Get email and check if it's empty
                user_email = (user.email or "").strip()
                
                if not user_email or user_email.lower() == "none" or user_email.lower() == "null":
                    # Redirect to profile page first if email is empty
                    messages.info(request, "Please complete your profile")
                    return redirect("profile")  # Redirect to profile page
                user_role = (user.role or "").strip().upper()
                
                if user_role == "SUPERADMIN":
                    return redirect("superadmin_dashboard")
                elif user_role == "PRINCIPAL":
                    return redirect("dashboard")
                elif user_role == "HOD":
                    return redirect("dashboard")
                else:
                    return redirect("dashboard")
            else:
                messages.error(request, "Invalid password")
                
        except UserDetail.DoesNotExist:
            messages.error(request, "User does not exist")
            
    return render(request, "index.html")

# SIMPLE SUPER ADMIN DASHBOARD
# In your views.py, update the superadmin_dashboard_view function:
def superadmin_dashboard_view(request):
    userid = request.session.get("userid")
    if not userid:
        return redirect("login")
    
    try:
        user = UserDetail.objects.get(userid=userid)
        
        # Check if user is SUPERADMIN
        user_role = (user.role or "").strip().upper()
        if user_role != "SUPERADMIN":
            # If not superadmin, redirect to normal dashboard
            return redirect("dashboard")
        
        # Get basic statistics
        total_users = UserDetail.objects.count()
        total_hods = UserDetail.objects.filter(role="hod").count()
        total_principals = UserDetail.objects.filter(role="principal").count()
        total_faculty = UserDetail.objects.filter(role="faculty").count()
        
        # NEW: Get leave statistics for charts
        all_leaves = LeaveRequest.objects.all()
        
        # 1. Leave Status Distribution
        status_distribution = {
            'approved': all_leaves.filter(current_status__in=['approved', 'auto_approved']).count(),
            'pending': all_leaves.filter(current_status__in=['applied', 'viewed_by_hod', 'viewed_by_principal', 'forwarded', 'remarks']).count(),
            'rejected': all_leaves.filter(current_status='rejected').count(),
        }
        
        # 2. Leave Type Distribution - DYNAMIC FROM DATABASE
        all_active_leave_types = LeaveType.objects.filter(is_active=True).order_by('code')
        leave_type_distribution = {}
        for leave_type_obj in all_active_leave_types:
            leave_type_distribution[leave_type_obj.code] = all_leaves.filter(
                leave_type=leave_type_obj.code,
                current_status__in=['approved', 'auto_approved']
            ).count()
        
        # 3. Department-wise Leave Count - FIXED TO SHOW ALL DEPARTMENTS
        all_departments = Department.objects.filter(is_active=True).order_by('name')
        department_leave_counts = {}
        department_short_names = {}

        for dept in all_departments:
            dept_users = UserDetail.objects.filter(department=dept)
            dept_leaves = all_leaves.filter(
                user__in=dept_users,
                current_status__in=['approved', 'auto_approved']
            ).count()
            
            # Always include all departments, even with 0 leaves
            department_leave_counts[dept.short_name if dept.short_name else dept.name] = dept_leaves
            
            # Store department info
            department_short_names[dept.id] = dept.short_name if dept.short_name else dept.name
        
        # In superadmin_dashboard_view function, replace these sections:

        # 6. Gender-wise Distribution - FIXED: Count actual users, not leaves
        gender_distribution = {
            'Male': UserDetail.objects.filter(gender='Male').exclude(role__iexact='superadmin').count(),
            'Female': UserDetail.objects.filter(gender='Female').exclude(role__iexact='superadmin').count(),
        }

        # 7. Role-wise Distribution - FIXED: Count actual users, include clerk as faculty
        total_faculty_with_clerk = UserDetail.objects.filter(
            Q(role='faculty') | Q(role='clerk')
        ).exclude(role__iexact='superadmin').count()

        total_hods = UserDetail.objects.filter(role='hod').exclude(role__iexact='superadmin').count()
        total_principals = UserDetail.objects.filter(role='principal').exclude(role__iexact='superadmin').count()

        role_distribution = {
            'Faculty': total_faculty_with_clerk,
            'HOD': total_hods,
            'Principal': total_principals,
        }
        # Get current year and month for context
        current_year = timezone.now().year
        current_month = timezone.now().month

        # For Quick Stats - add year context
        leaves_this_year = all_leaves.filter(
            from_date__year=current_year,
            current_status__in=['approved', 'auto_approved']
        ).count()
        # Update total_faculty variable to include clerks
        total_faculty = total_faculty_with_clerk  # This will be used in other calculations

        # Also fix the earlier total_faculty calculation (remove or comment the old one):
        # total_faculty = UserDetail.objects.filter(role="faculty").count()  # OLD - remove this
        
        # 8. Average Leaves per User
        avg_leaves_per_user = 0
        if total_users > 0:
            total_approved_leaves = all_leaves.filter(current_status__in=['approved', 'auto_approved']).count()
            avg_leaves_per_user = round(total_approved_leaves / total_users, 2)
        
        # 9. Emergency Leave Analysis
        el_stats = {
            'total': all_leaves.filter(leave_type='EL').count(),
            'approved': all_leaves.filter(leave_type='EL', current_status__in=['approved', 'auto_approved']).count(),
            'rejected': all_leaves.filter(leave_type='EL', current_status='rejected').count(),
            'pending': all_leaves.filter(leave_type='EL', current_status__in=['applied', 'viewed_by_hod', 'viewed_by_principal', 'forwarded', 'remarks']).count(),
        }
        
        # 10. Recent Activity (last 7 days) - FIXED: Check if updated_at exists, fallback to created_at
        seven_days_ago = timezone.now() - timedelta(days=7)
        
        # Try to use updated_at, fallback to created_at if field doesn't exist
        try:
            # Check if updated_at field exists by trying a query
            test_query = all_leaves.filter(updated_at__gte=seven_days_ago).exists()
            use_updated_field = 'updated_at'
        except:
            use_updated_field = 'created_at'
        
        if use_updated_field == 'updated_at':
            recent_activity = {
                'new_leaves': all_leaves.filter(created_at__gte=seven_days_ago).count(),
                'approved_leaves': all_leaves.filter(
                    updated_at__gte=seven_days_ago,
                    current_status__in=['approved', 'auto_approved']
                ).count(),
                'rejected_leaves': all_leaves.filter(
                    updated_at__gte=seven_days_ago,
                    current_status='rejected'
                ).count(),
            }
        else:
            # Fallback to created_at
            recent_activity = {
                'new_leaves': all_leaves.filter(created_at__gte=seven_days_ago).count(),
                'approved_leaves': all_leaves.filter(
                    created_at__gte=seven_days_ago,
                    current_status__in=['approved', 'auto_approved']
                ).count(),
                'rejected_leaves': all_leaves.filter(
                    created_at__gte=seven_days_ago,
                    current_status='rejected'
                ).count(),
            }
        
        # ========== NEW CALCULATIONS ==========
        # Calculate today's leaves
        today = timezone.now().date()
        today_leaves_count = all_leaves.filter(from_date=today).count()

        # Calculate rejection rate
        total_leaves_count = all_leaves.count()
        rejection_rate = 0
        if total_leaves_count > 0:
            rejection_rate = (status_distribution['rejected'] / total_leaves_count) * 100

        # Calculate average leaves per faculty
        avg_leaves_per_faculty = 0
        if total_faculty > 0 and 'Faculty' in role_distribution:
            avg_leaves_per_faculty = role_distribution['Faculty'] / total_faculty
        
        # ========== END NEW CALCULATIONS ==========
        
        # Find most common leave type
        max_leave_type = None
        if leave_type_distribution:
            # Find the leave type with maximum count
            max_count = 0
            for leave_type, count in leave_type_distribution.items():
                if count > max_count:
                    max_count = count
                    max_leave_type = leave_type
        
        # Prepare data for JavaScript
        chart_data = {
            'status_labels': list(status_distribution.keys()),
            'status_data': list(status_distribution.values()),
            'leave_type_labels': list(leave_type_distribution.keys()),
            'leave_type_data': list(leave_type_distribution.values()),
            'department_labels': list(department_leave_counts.keys()),
            'department_data': list(department_leave_counts.values()),
            'gender_labels': list(gender_distribution.keys()),
            'gender_data': list(gender_distribution.values()),
            'role_labels': list(role_distribution.keys()),
            'role_data': list(role_distribution.values()),
        }
        
        # ========== PRINCIPAL LEAVES FOR SUPERADMIN APPROVAL ==========
        pending_principal_leaves = 0
        principal_leaves = []

        # Fetch principal leaves that need superadmin approval
        current_date = timezone.now().date()
        one_day_ago = timezone.now() - timedelta(hours=24)

        # Get principal leaves that need superadmin action
        principal_leaves = LeaveRequest.objects.filter(
            user__role='principal',  # ✅ ONLY principal's own leaves
            superadmin_approved='pending',  # Still pending
            superadmin_action_taken=False,  # ✅ ADD THIS LINE
            current_status__in=['applied', 'viewed_by_superadmin']
        ).filter(
            Q(to_date__gte=current_date) |  # Regular leaves
            Q(
                Q(leave_type='EL') & 
                Q(created_at__gte=one_day_ago)  # Emergency leaves time limit
            )
        ).select_related('user').order_by("-created_at")

        pending_principal_leaves = principal_leaves.count()
        
        # Render superadmin dashboard template
        return render(request, "superadmin_dashboard.html", {
            "user": user,
            "total_users": total_users,
            "total_hods": total_hods,
            "total_principals": total_principals,
            "total_faculty": total_faculty,
            "chart_data_json": json.dumps(chart_data, cls=DjangoJSONEncoder),
            "avg_leaves_per_user": avg_leaves_per_user,
            "el_stats": el_stats,
            "recent_activity": recent_activity,
            "status_distribution": status_distribution,
            "leave_type_distribution": leave_type_distribution,
            "department_leave_counts": department_leave_counts,
            "max_leave_type": max_leave_type,
            "pending_principal_leaves": pending_principal_leaves,
            "principal_leaves": principal_leaves,
            "now": timezone.now(),
            "today_leaves_count": today_leaves_count,  # ADD THIS
            "rejection_rate": round(rejection_rate, 1),  # ADD THIS
            "avg_leaves_per_faculty": round(avg_leaves_per_faculty, 1),  # ADD THIS
            "current_year": current_year,
            "current_month": current_month,
            "leaves_this_year": leaves_this_year,
        })
        
    except UserDetail.DoesNotExist:
        return redirect("login")
    


@require_POST
def superadmin_approve_leave(request, leave_id):
    """Superadmin approves a principal's leave - FIXED VERSION"""
    print(f"\n=== FIXED: SUPERADMIN APPROVE FUNCTION ===")
    
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "Not logged in")
        return redirect("login")

    try:
        user = UserDetail.objects.get(userid=userid)
        if user.role.lower() != "superadmin":
            messages.error(request, "Only superadmin can approve leaves")
            return redirect("dashboard")
        
        leave = LeaveRequest.objects.get(id=leave_id)
        
        if leave.user.role.lower() != "principal":
            messages.error(request, "Can only approve principal's leaves")
            return redirect("departmental_approvals")
        
        if leave.superadmin_action_taken:
            messages.error(request, "Already processed")
            return redirect("departmental_approvals")
        
        print(f"Before update - ID: {leave.id}")
        print(f"Before update - Superadmin Approved: {leave.superadmin_approved}")
        print(f"Before update - Superadmin Action Taken: {leave.superadmin_action_taken}")
        
        # ✅ USE DIRECT DATABASE UPDATE - BYPASSES MODEL SAVE() LOGIC
        with transaction.atomic():
            # Update leave directly in database
            updated = LeaveRequest.objects.filter(id=leave_id).update(
                superadmin=user,
                superadmin_approved='approved',
                superadmin_action_taken=True,
                superadmin_viewed=True,
                superadmin_viewed_at=timezone.now(),
                current_status='approved',
                principal_approved='approved',
                principal_action_taken=True,
                principal=leave.user,
                principal_viewed=True,
                principal_viewed_at=timezone.now(),
                updated_at=timezone.now()
            )
            
            
            # Refresh the leave object
            leave.refresh_from_db()
            
            lt = (leave.leave_type or "").strip().upper()
            days = abs(leave.no_of_days)

            # Check if leave type exists in database
            try:
                leave_type_obj = LeaveType.objects.get(code=lt)
                
                # Update balance dynamically
                if hasattr(leave.user, lt):
                    update_kwargs = {lt: F(lt) + days}
                    UserDetail.objects.filter(id=leave.user.id).update(**update_kwargs)
                else:
                    print(f"Warning: Field '{lt}' not found in UserDetail model")
                    
            except LeaveType.DoesNotExist:
                print(f"Error: Leave type '{lt}' not found in database")
        
        print("=== UPDATE SUCCESSFUL ===")
        messages.success(request, "Principal's leave approved successfully")
        
    except Exception as e:
        print(f"ERROR: {str(e)}")
        import traceback
        traceback.print_exc()
        messages.error(request, f"Error: {str(e)}")
    
    return redirect("departmental_approvals")
    
@require_POST
def superadmin_reject_leave(request, leave_id):
    """Superadmin rejects a principal's leave - FIXED VERSION"""
    print(f"\n=== FIXED: SUPERADMIN REJECT FUNCTION ===")
    
    userid = request.session.get("userid")
    if not userid:
        return JsonResponse({'status': 'error', 'message': 'Not logged in'}, status=401)

    try:
        user = UserDetail.objects.get(userid=userid)
        if user.role.lower() != "superadmin":
            return JsonResponse({'status': 'error', 'message': 'Only superadmin can reject leaves'}, status=403)
        
        leave = LeaveRequest.objects.get(id=leave_id)
        
        if leave.user.role.lower() != "principal":
            return JsonResponse({'status': 'error', 'message': 'Can only reject principal leaves'})
        
        if leave.superadmin_action_taken:
            return JsonResponse({'status': 'error', 'message': 'Already processed'})
        
        rejection_reason = request.POST.get('rejection_reason', '').strip()
        
        if not rejection_reason:
            return JsonResponse({'status': 'error', 'message': 'Please provide a rejection reason'})
        
        # ✅ USE DIRECT DATABASE UPDATE
        with transaction.atomic():
            LeaveRequest.objects.filter(id=leave_id).update(
                superadmin=user,
                superadmin_approved='rejected',
                superadmin_action_taken=True,
                superadmin_viewed=True,
                superadmin_viewed_at=timezone.now(),
                current_status='rejected',
                principal_approved='rejected',
                principal_action_taken=True,
                principal=leave.user,
                principal_viewed=True,
                principal_viewed_at=timezone.now(),
                rejection_reason=rejection_reason,
                rejected_by="Superadmin",
                needs_user_action=True,
                show_rejection_reason_to_faculty=True,
                updated_at=timezone.now()
            )
        
        return JsonResponse({
            'status': 'success', 
            'message': 'Leave rejected successfully',
            'redirect': reverse('departmental_approvals')
        })
        
    except Exception as e:
        print(f"ERROR: {str(e)}")
        return JsonResponse({'status': 'error', 'message': str(e)})
  # ✅ custom token generator
def forgot_password(request):
    if request.method == 'POST':
        email = request.POST.get('email')
        userid = request.POST.get('userid')
        try:
            user = UserDetail.objects.get(email=email, userid=userid)
        except UserDetail.DoesNotExist:
            return HttpResponseBadRequest("User ID and Email do not match.")

        # Generate token and reset link
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = token_generator.make_token(user)

        reset_link = request.build_absolute_uri(
            reverse('reset_password', kwargs={'uidb64': uid, 'token': token})
        )

        message = render_to_string('password_reset_email.html', {
            'user': user,
            'reset_link': reset_link
        })

        subject = 'Reset Your Password'
        from_email = settings.DEFAULT_FROM_EMAIL
        to = [user.email]

        email_msg = EmailMultiAlternatives(subject, '', from_email, to)
        email_msg.attach_alternative(message, "text/html")
        email_msg.send()

        return HttpResponse("Reset link sent.")
    
    return HttpResponseBadRequest("Invalid request.")

def reset_password(request, uidb64, token):
    try:
        uid = urlsafe_base64_decode(uidb64).decode()
        user = UserDetail.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, UserDetail.DoesNotExist):
        user = None

    if user is not None and token_generator.check_token(user, token):
        if request.method == "POST":
            new_password = request.POST.get("password")
            user.password = make_password(new_password)
            user.save()
            messages.success(request, "Password reset successfully.")
            return redirect('login')

        return render(request, 'reset_password.html', {'validlink': True})
    else:
        return render(request, 'reset_password.html', {'validlink': False})


def logout_view(request):
    logout(request)
    return redirect('login')  # Or wherever you want to redirect after logout

def signup_view(request):
    departments = Department.objects.filter(is_active=True).order_by('name')
    designations = Designation.objects.filter(is_active=True).order_by('name')
    
    if request.method == "POST":
        # Check if it's an import request - FIXED VERSION
        if 'import_excel' in request.FILES:
            excel_file = request.FILES['import_excel']
            
            # DEBUG: Print file info
            print(f"Excel file received: {excel_file.name}, Size: {excel_file.size}")
            
            try:
                # Read the Excel file
                df = pd.read_excel(excel_file)
                
                # DEBUG: Print DataFrame info
                print(f"Excel columns: {list(df.columns)}")
                print(f"Excel shape: {df.shape}")
                print(f"First few rows:\n{df.head()}")
                
                # Check required columns
                required_columns = ['userid', 'name', 'role']
                missing_columns = [col for col in required_columns if col not in df.columns]
                
                if missing_columns:
                    messages.error(request, f"Excel file must contain these columns: {', '.join(missing_columns)}")
                    return render(request, "signup.html", {
                        "departments": departments,
                        "designations": designations
                    })
                
                # Process each row
                success_count = 0
                error_rows = []
                
                with transaction.atomic():
                    for index, row in df.iterrows():
                        try:
                            userid = str(row['userid']).strip()
                            name = str(row['name']).strip()
                            role = str(row['role']).strip().lower()
                            
                            # Validate userid - ensure it's not empty
                            if not userid or userid.lower() in ['', 'nan', 'none']:
                                error_rows.append(f"Row {index+2}: User ID is empty")
                                continue
                                
                            # Validate name
                            if not name or name.lower() in ['', 'nan', 'none']:
                                error_rows.append(f"Row {index+2}: Name is empty")
                                continue
                                
                            # Validate role
                            valid_roles = ['principal', 'hod', 'faculty', 'clerk' ,'staff']
                            if not role or role.lower() in ['', 'nan', 'none']:
                                error_rows.append(f"Row {index+2}: Role is empty")
                                continue
                                
                            if role not in valid_roles:
                                error_rows.append(f"Row {index+2}: Invalid role '{role}' - must be one of {', '.join(valid_roles)}")
                                continue
                            
                            # Check if user already exists
                            if UserDetail.objects.filter(userid=userid).exists():
                                error_rows.append(f"Row {index+2}: User ID {userid} already exists")
                                continue
                            
                            # Create user with hashed password (default password = userid)
                            hashed_password = make_password(userid)
                            user = UserDetail.objects.create(
                                userid=userid,
                                name=name,
                                role=role,
                                password=hashed_password
                            )
                            
                            # Optional: Add department if present in Excel
                            if 'department' in df.columns:
                                dept_name = str(row['department']).strip()
                                if dept_name and dept_name.lower() not in ['', 'nan', 'none']:
                                    try:
                                        # Try exact match first, then case-insensitive
                                        department = Department.objects.filter(
                                            is_active=True
                                        ).filter(
                                            Q(name__iexact=dept_name) | 
                                            Q(short_name__iexact=dept_name) |
                                            Q(code__iexact=dept_name)
                                        ).first()
                                        
                                        if department:
                                            user.department = department
                                        else:
                                            # Department doesn't exist - log but continue
                                            error_rows.append(f"Row {index+2}: Department '{dept_name}' not found - user created without department")
                                    except Exception as e:
                                        print(f"Error setting department for row {index+2}: {e}")
                            
                            # Optional: Add designation if present in Excel
                            if 'designation' in df.columns:
                                desig_name = str(row['designation']).strip()
                                if desig_name and desig_name.lower() not in ['', 'nan', 'none']:
                                    try:
                                        # Try exact match first, then case-insensitive
                                        designation = Designation.objects.filter(
                                            is_active=True
                                        ).filter(
                                            Q(name__iexact=desig_name)
                                        ).first()
                                        
                                        if designation:
                                            user.designation = designation
                                        else:
                                            # Designation doesn't exist - log but continue
                                            error_rows.append(f"Row {index+2}: Designation '{desig_name}' not found - user created without designation")
                                    except Exception as e:
                                        print(f"Error setting designation for row {index+2}: {e}")
                            
                            user.save()
                            success_count += 1
                            print(f"Successfully created user: {userid} - {name}")
                            
                        except Exception as e:
                            error_msg = f"Row {index+2}: Error - {str(e)}"
                            error_rows.append(error_msg)
                            print(f"Error in row {index+2}: {e}")
                            continue
                
                # Show success/error messages
                if success_count > 0:
                    messages.success(request, f"Successfully imported {success_count} users")
                
                if error_rows:
                    # Show first 5 errors in message, rest in debug
                    display_errors = error_rows[:5]
                    error_message = f"Some errors occurred: " + ", ".join(display_errors)
                    if len(error_rows) > 5:
                        error_message += f" ... and {len(error_rows) - 5} more errors"
                    messages.warning(request, error_message)
                    
                    # Print all errors to console for debugging
                    print("All errors during import:")
                    for err in error_rows:
                        print(f"  - {err}")
                    
            except Exception as e:
                error_msg = f"Error reading Excel file: {str(e)}"
                messages.error(request, error_msg)
                print(f"Excel read error: {e}")
            
            return render(request, "signup.html", {
                "departments": departments,
                "designations": designations
            })
        
        # Original single user signup code
        userid = request.POST.get("userid")
        name = request.POST.get("name")
        role = request.POST.get("role")
        department_id = request.POST.get("department")
        designation_id = request.POST.get("designation")
        
        if UserDetail.objects.filter(userid=userid).exists():
            messages.error(request, "User ID already exists")
        else:
            hashed_password = make_password(userid)
            user = UserDetail.objects.create(
                userid=userid,
                name=name,
                role=role,
                password=hashed_password
            )
            
            if department_id:
                try:
                    user.department = Department.objects.get(id=department_id)
                except Department.DoesNotExist:
                    pass
            
            if designation_id:
                try:
                    user.designation = Designation.objects.get(id=designation_id)
                except Designation.DoesNotExist:
                    pass
            
            user.save()
            messages.success(request, "User registered successfully")
            return redirect("dashboard")
    
    return render(request, "signup.html", {
        "departments": departments,
        "designations": designations
    })
def profile_view(request):
    try:
        user = UserDetail.objects.get(userid=request.session.get("userid"))
    except UserDetail.DoesNotExist:
        messages.error(request, "User profile not found. Please contact admin.")
        return redirect("login")
     # ✅ ADD THIS LINE
    is_superadmin = user.role.lower() == "superadmin"
    # Get dynamic departments and designations
    departments = Department.objects.filter(is_active=True).order_by('name')
    designations = Designation.objects.filter(is_active=True).order_by('name')
    # Get all active leave types for reference
    leavetypes = LeaveType.objects.filter(is_active=True).order_by('name')
    is_clerk_or_superadmin = user.role.lower() in ["clerk", "superadmin"]
    if request.method == "POST":
        # Get the submitted email
        submitted_email = request.POST.get("email", user.email)
        
        # Check if email is being changed to an existing email (excluding current user)
        if submitted_email != user.email:
            if UserDetail.objects.filter(email=submitted_email).exclude(userid=user.userid).exists():
                messages.error(request, "This email is already registered with another account.")
                return render(request, "profile.html", {
                    "user": user,
                    "departments": departments,
                    "designations": designations,
                    "leavetypes": leavetypes,
                    "is_clerk_or_superadmin": is_clerk_or_superadmin,
                    "is_superadmin": is_superadmin  # ✅ ADD THIS
                })
         # Get department and designation IDs from POST data
        department_id = request.POST.get("department")
        designation_id = request.POST.get("designation")
                # ✅ SUPERADMIN: Only update limited fields
        if is_superadmin:
            # For superadmin, update only userid, name, email, role
            user.name = request.POST.get("name", user.name)
            user.email = submitted_email
            user.role = request.POST.get("role", user.role)
            
            # Clear department and designation for superadmin
            user.department = None
            user.designation = None
            user.gender = None
            user.phone = None
        else:
            # For non-superadmin users
            user.name = request.POST.get("name", user.name)
            user.gender = request.POST.get("gender", user.gender)
            user.email = submitted_email
            user.phone = request.POST.get("phone", user.phone)
        # 🔴 IMPORTANT: Only validate department/designation for NON-clerk users
        if not is_clerk_or_superadmin:
            # For faculty/HOD/principal, department and designation are REQUIRED
            if not department_id:
                messages.error(request, "Department is required.")
                return render(request, "profile.html", {
                    "user": user,
                    "departments": departments,
                    "designations": designations,
                    "leavetypes": leavetypes,
                    "is_clerk_or_superadmin": is_clerk_or_superadmin,
                    "is_superadmin": is_superadmin  # ✅ ADD THIS LINE
                })
            if not designation_id:
                messages.error(request, "Designation is required.")
                return render(request, "profile.html", {
                    "user": user,
                    "departments": departments,
                    "designations": designations,
                    "leavetypes": leavetypes,
                    "is_clerk_or_superadmin": is_clerk_or_superadmin,
                    "is_superadmin": is_superadmin  # ✅ ADD THIS LINE
                })
        if department_id:
            try:
                user.department = Department.objects.get(id=department_id)
            except Department.DoesNotExist:
                messages.error(request, "Selected department does not exist.")
        
        # Set designation if selected
        if designation_id:
            try:
                user.designation = Designation.objects.get(id=designation_id)
            except Designation.DoesNotExist:
                messages.error(request, "Selected designation does not exist.")

        password = request.POST.get("password")
        if password and not check_password(password, user.password):
            user.password = make_password(password)

        try:
            user.save()
            
            # ✅ Refresh session so dashboard gets updated values
            request.session["userid"] = user.userid
            request.session["name"] = user.name
        
            # ========== DYNAMIC LEAVE TYPE BALANCE UPDATES ==========
            # Get all active leave types from database
            all_active_leave_types = LeaveType.objects.filter(is_active=True).order_by('code')

            # Store each leave type balance in session
            for leave_type in all_active_leave_types:
                leave_code = leave_type.code.upper()
                
                # Get balance from JSON field
                balance_value = user.get_leave_balance(leave_code)
                request.session[leave_code] = balance_value

            # Store LOP as special leave type
            lop_balance = user.get_leave_balance('LOP')
            request.session["LOP"] = lop_balance

            messages.success(request, "Profile updated successfully.")
            return redirect("dashboard")
            
        except IntegrityError:
            messages.error(request, "This email is already registered with another account.")
            return render(request, "profile.html", {
                "user": user,
                "departments": departments,
                "designations": designations,
                "leavetypes": leavetypes,
                "is_clerk_or_superadmin": is_clerk_or_superadmin,
                "is_superadmin": is_superadmin
            })

    return render(request, "profile.html", {
        "user": user,
        "departments": departments,
        "designations": designations,
        "leavetypes": leavetypes,
        "is_clerk_or_superadmin": is_clerk_or_superadmin,  # Pass this to template
        "is_superadmin": is_superadmin  # ✅ ADD THIS LINE
    })

def apply_leave_balance_impact(user, leave_type_obj, days, operation='deduct'):
    """
    Apply leave balance impact based on leave type conditions
    operation: 'deduct' or 'add' (for cancellation)
    """
    if leave_type_obj.balance_impact == 'no_impact':
        return  # Does not affect any balance
    
    elif leave_type_obj.balance_impact == 'deducts_balance':
        # Get the main balance field (you can make this configurable)
        # For now, we'll use CL as the main balance
        if operation == 'deduct':
            user.CL -= days
            if user.CL < 0:
                user.LOP += abs(user.CL)
                user.CL = 0
        else:  # add back (cancellation)
            user.CL += days
    
    elif leave_type_obj.balance_impact == 'special_balance':
        # You can create special balance fields or handle differently
        # For now, we'll create a custom field or use LOP
        pass
    
    user.save()

def leave_form(request, leave_id=None):
    
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in to apply for leave.")
        return redirect("login")

    try:
        user = UserDetail.objects.get(userid=userid)
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("login")
     # Get available leave types for this user
    # Based on gender, department, and designation restrictions
    available_leave_types = LeaveType.objects.filter(is_active=True)
    
    # Filter by gender if specified
    if user.gender:
        available_leave_types = available_leave_types.filter(
            Q(gender_specific='any') | Q(gender_specific=user.gender.lower())
        )
    
    # Filter by department if specified
    if user.department:
        available_leave_types = available_leave_types.filter(
            Q(allowed_departments__isnull=True) | Q(allowed_departments=user.department)
        )
    
    # Filter by designation if specified
    if user.designation:
        available_leave_types = available_leave_types.filter(
            Q(allowed_designations__isnull=True) | Q(allowed_designations=user.designation)
        )
     # Get all active departments for dropdown (in case user needs to see)
    all_departments = Department.objects.filter(is_active=True).order_by('name')
    
    # Get all active designations for dropdown
    all_designations = Designation.objects.filter(is_active=True).order_by('name')
    
    # Get available branches for class arrangements (you can make this dynamic too)
    # For now, we'll keep your static branches
    show_maternity = (str(user.gender).lower() == "female")
    leave_instance = None
    class_arrangements = []
    existing_documents = []  # Add this line
    if leave_id:
        leave_instance = get_object_or_404(LeaveRequest, id=leave_id, user=user)
        if not leave_instance.can_update_cancel:
            messages.error(request, "You cannot update this leave as it has already been processed by HOD or Principal.")
            return redirect("dashboard")
        class_arrangements = leave_instance.class_arrangements.all()
        existing_documents = leave_instance.documents.all()  # This works for UPDATE
    else:
        # For new leave creation
        leave_instance = None
        class_arrangements = []
        existing_documents = []  # Explicitly set for new leave
    if request.method == "POST":
        leave_type = request.POST.get("leave_type")
        from_date = parse_date(request.POST.get("from_date"))
        to_date = parse_date(request.POST.get("to_date"))
        reason = request.POST.get("reason")
        contact_details = request.POST.get("contact_details")
        
        # ========== CRITICAL: Get the leave type object FIRST ==========
        try:
            leave_type_obj = LeaveType.objects.get(code=leave_type.upper())
        except LeaveType.DoesNotExist:
            messages.error(request, "Invalid leave type selected.")
            return redirect("leave_form")
        
        # ========== VALIDATE USING CONDITIONS ==========
        # Calculate total calendar days for validation
        delta = to_date - from_date
        total_calendar_days = delta.days + 1
        
        is_valid, error_messages = validate_leave_application(
            user, leave_type_obj, from_date, to_date, total_calendar_days
        )
        
        if not is_valid:
            for error in error_messages:
                messages.error(request, error)
            return redirect("leave_form")
        
        # ========== CALCULATE DAYS BASED ON COUNTING LOGIC ==========
        if leave_type_obj.counting_logic == 'all_days':
            # Count all days including Sundays
            no_of_days = total_calendar_days
            sunday_count = 0
            
        elif leave_type_obj.counting_logic == 'exclude_sundays':
            # Count only non-Sunday days
            no_of_days = sum(
                1 for i in range(total_calendar_days)
                if (from_date + timedelta(days=i)).weekday() != 6
            )
            sunday_count = total_calendar_days - no_of_days
            
        elif leave_type_obj.counting_logic == 'exclude_weekends':
            # Exclude both Saturday and Sunday
            no_of_days = sum(
                1 for i in range(total_calendar_days)
                if (from_date + timedelta(days=i)).weekday() not in [5, 6]
            )
            weekend_count = total_calendar_days - no_of_days
            sunday_count = sum(
                1 for i in range(total_calendar_days)
                if (from_date + timedelta(days=i)).weekday() == 6
            )
            
        else:  # 'working_days'
            # Count Monday to Friday only
            no_of_days = sum(
                1 for i in range(total_calendar_days)
                if (from_date + timedelta(days=i)).weekday() < 5
            )
            sunday_count = sum(
                1 for i in range(total_calendar_days)
                if (from_date + timedelta(days=i)).weekday() == 6
            )
        
        # Log a message about excluded Sundays
        if sunday_count > 0:
            messages.info(request, f"Note: {sunday_count} Sunday(s) were automatically excluded from your leave count.")
        # FIX: Handle HOD assignment differently for principals
        hod_user = None
        is_principal = (user.role or "").strip().lower() == "principal"
        
        if not is_principal:
            # For non-principals, try to find their department HOD
            try:
                hod_user = UserDetail.objects.get(department=user.department, role="hod")
            except UserDetail.DoesNotExist:
                messages.error(request, "No HOD found for your department.")
                return redirect("leave_form")

        try:
            if leave_instance:
                # UPDATE - Reset approval chain when leave is modified
                leave_instance.leave_type = leave_type
                leave_instance.from_date = from_date
                leave_instance.to_date = to_date
                leave_instance.no_of_days = no_of_days
                leave_instance.reason = reason
                leave_instance.contact_details = contact_details
                
                # Reset approvals based on user role
                user_role = (user.role or "").strip().lower()
                if user_role == "hod":
                    # HOD's own leave - reset only principal approval
                    leave_instance.principal_approved = LeaveRequest.PENDING
                    leave_instance.principal_action_taken = False  # Reset this!
                    leave_instance.forwarded_to_principal = False  # 🔥 Reset this!
                    leave_instance.hod_remarks = ""  # Clear HOD remarks
                    leave_instance.forwarded_with_remarks = False
                    leave_instance.hod_responded = False  # Reset this!
                elif user_role == "principal":
                    # Principal's leave - keep auto-approved status
                    pass  # Don't reset for principal
                else:
                    # Regular user - reset both approvals
                    leave_instance.hod_approved = LeaveRequest.PENDING
                    leave_instance.principal_approved = LeaveRequest.PENDING
                    leave_instance.hod_remarks = ""  # Clear HOD remarks
                    leave_instance.forwarded_to_principal = False  # 🔥 Reset this!
                    leave_instance.forwarded_with_remarks = False
                    leave_instance.hod_responded = False  # Reset this!
                    leave_instance.principal_action_taken = False  # Reset this!
                    leave_instance.is_auto_approved = False  # Reset this!
                
                leave_instance.save()
                                # Handle file uploads for UPDATE
                files = request.FILES.getlist('proof_documents')
                for file in files:
                    if file.size > 10 * 1024 * 1024:  # 10MB limit
                        messages.error(request, f"File {file.name} exceeds 10MB limit.")
                        continue
                    
                    original_name = file.name
                    file_extension = os.path.splitext(original_name)[1].lower()
                    
                    # Create LeaveDocument instance
                    LeaveDocument.objects.create(
                        leave_request=leave_instance,
                        document=file,
                        file_name=original_name,
                        file_size=file.size,
                        file_type=file_extension[1:] if file_extension else 'unknown'
                    )

                # Delete old arrangements and recreate
                leave_instance.class_arrangements.all().delete()

                # Save class arrangements for each day
                days_applied = int(request.POST.get("days_applied", 1))
                
                for day_num in range(1, days_applied + 1):
                    # Check if this day has any class arrangements
                    branch = request.POST.get(f"day{day_num}_branch1")
                    if branch:  # Only create if at least one class is arranged for this day
                        # Count how many classes are arranged for this day
                        class_count = 0
                        for i in range(1, 8):  # Max 7 classes per day
                            if request.POST.get(f"day{day_num}_branch{i}"):
                                class_count += 1
                            else:
                                break
                        
                        # Create class arrangements for this day
                        for class_num in range(1, class_count + 1):
                            branch = request.POST.get(f"day{day_num}_branch{class_num}")
                            if branch:
                                ClassArrangement.objects.create(
                                    leave_request=leave_instance,
                                    branch=branch,
                                    year=request.POST.get(f"day{day_num}_year{class_num}"),
                                    section=request.POST.get(f"day{day_num}_section{class_num}"),
                                    period=request.POST.get(f"day{day_num}_period{class_num}"),
                                    subject=request.POST.get(f"day{day_num}_subject{class_num}"),
                                    covering_faculty=request.POST.get(f"day{day_num}_staff_name{class_num}")
                                )

                messages.success(request, "Leave request updated successfully.")

            else:
                # CREATE - Check if user is principal for auto-approval
                leave_instance = LeaveRequest(
                    user=user,
                    hod=hod_user,  # This will be None for principals
                    leave_type=leave_type,
                    from_date=from_date,
                    to_date=to_date,
                    no_of_days=no_of_days,
                    reason=reason,
                    contact_details=contact_details,
                    hod_approved=LeaveRequest.PENDING,
                    principal_approved=LeaveRequest.PENDING,
                    forwarded_to_principal=False,  # Important: Not forwarded yet
                    forwarded_with_remarks=False   # Not forwarded with remarks
                )
                leave_instance.save()
                files = request.FILES.getlist('proof_documents')
                for file in files:
                    if file.size > 10 * 1024 * 1024:  # 10MB limit
                        messages.error(request, f"File {file.name} exceeds 10MB limit.")
                        continue
                    
                    original_name = file.name
                    file_extension = os.path.splitext(original_name)[1].lower()
                    
                    # Create LeaveDocument instance for NEW leave
                    LeaveDocument.objects.create(
                        leave_request=leave_instance,  # Now leave_instance has an ID
                        document=file,
                        file_name=original_name,
                        file_size=file.size,
                        file_type=file_extension[1:] if file_extension else 'unknown'
                    )

                # Save class arrangements for each day
                days_applied = int(request.POST.get("days_applied", 1))
                
                for day_num in range(1, days_applied + 1):
                    # Check if this day has any class arrangements
                    branch = request.POST.get(f"day{day_num}_branch1")
                    if branch:  # Only create if at least one class is arranged for this day
                        # Count how many classes are arranged for this day
                        class_count = 0
                        for i in range(1, 8):  # Max 7 classes per day
                            if request.POST.get(f"day{day_num}_branch{i}"):
                                class_count += 1
                            else:
                                break
                        
                        # Create class arrangements for this day
                        for class_num in range(1, class_count + 1):
                            branch = request.POST.get(f"day{day_num}_branch{class_num}")
                            if branch:
                                ClassArrangement.objects.create(
                                    leave_request=leave_instance,
                                    branch=branch,
                                    year=request.POST.get(f"day{day_num}_year{class_num}"),
                                    section=request.POST.get(f"day{day_num}_section{class_num}"),
                                    period=request.POST.get(f"day{day_num}_period{class_num}"),
                                    subject=request.POST.get(f"day{day_num}_subject{class_num}"),
                                    covering_faculty=request.POST.get(f"day{day_num}_staff_name{class_num}")
                                )

                if is_principal:
                    messages.success(request, f"Leave request submitted successfully for {no_of_days} days.")

        except ValidationError as e:
            messages.error(request, e.message_dict.get("__all__", ["Invalid data"])[0])
            return redirect("leave_form", leave_id=leave_id) if leave_id else redirect("leave_form")

        return redirect("dashboard")
    if leave_instance and leave_instance.leave_type:
    # Use leave_instance.leave_type instead of the undefined leave_type variable
        pass  # Your logic here if needed
    return render(request, "leave_form.html", {
        "user": user,
        "show_maternity": show_maternity,
        "leave": leave_instance,
        "class_arrangements": class_arrangements,
        "existing_documents": existing_documents,  # Add this
        "available_leave_types": available_leave_types,  # Add this line
        "all_departments": all_departments,  # Add this if needed in template
        "all_designations": all_designations,  # Add this if needed in template
    })

def dashboard_view(request):
    # 1) Check login
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in to view the dashboard.")
        return redirect("login")

    # 2) Fetch user and normalize role
    try:
        user = UserDetail.objects.get(userid=userid)
        user_role = (user.role or "").strip().lower()
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("login")
    
    if user_role == "superadmin":
        return redirect("superadmin_dashboard")
    current_date = timezone.now().date()

    pending_requests = LeaveRequest.objects.none()
    my_own_leaves = LeaveRequest.objects.none()
    rejected_leave_info = None

    # 3) PRINCIPAL VIEW - Only Principal can approve/reject
    if user_role == "principal":
        one_day_ago = timezone.now() - timedelta(hours=24)
        # All leaves that need principal's decision (except principal's own leaves)
        others_requests = LeaveRequest.objects.filter(
            # forwarded_to_principal=True,  # Leaves forwarded from HOD
            principal_action_taken=False,  # ← CHANGE TO THIS
            ).filter(
            Q(to_date__gte=current_date) |  # ✅ Keep this for regular leaves
            Q(
                Q(leave_type='EL') & 
                Q(created_at__gte=one_day_ago)  # ✅ ADD TIME LIMIT
            )
        ).exclude(user=user).select_related('user', 'hod').order_by("-created_at")

        # Principal's own leave applications
        my_own_leaves = LeaveRequest.objects.filter(
            user=user,
            ).filter(
            Q(to_date__gte=current_date) |  # ✅ Keep this for regular leaves
            Q(
                Q(leave_type='EL') & 
                Q(created_at__gte=one_day_ago)  # ✅ ADD TIME LIMIT
            )
            ).order_by("-created_at")

        pending_requests = others_requests
        # Check for rejected leaves for PRINCIPAL
        rejected_leaves = LeaveRequest.objects.filter(
            user=user,  # Principal's own leaves
            principal_approved="rejected",  # Check if principal rejected
            rejection_action_taken=False
        ).order_by("-created_at")
        
        if rejected_leaves.exists():
            rejected_leave = rejected_leaves.first()
            rejected_leave_info = {
                'leave_id': rejected_leave.id,
                'from_date': str(rejected_leave.from_date),
                'to_date': str(rejected_leave.to_date),
                'rejection_reason': rejected_leave.rejection_reason,
                'rejected_by': rejected_leave.rejected_by
            }
    

    # 4) HOD VIEW - HOD can only view and add remarks
     # 4) HOD VIEW - HOD can only view and add remarks
    elif user_role == "hod":
        one_day_ago = timezone.now() - timedelta(hours=24)
        # Department leaves for HOD to view (mark as viewed when accessed)
        department_requests = LeaveRequest.objects.filter(
            user__department=user.department,
            # forwarded_to_hod=True,
            hod_action_taken=False,      # ← ADD THIS
            principal_action_taken=False, # ← AND Principal hasn't acted
            ).filter(
            Q(to_date__gte=current_date) |  # ✅ Keep this for regular leaves
            Q(
                Q(leave_type='EL') & 
                Q(created_at__gte=one_day_ago)  # ✅ ADD TIME LIMIT
            )
            
        ).exclude(user=user).select_related('user').order_by("-created_at")

        # Mark as viewed when HOD accesses dashboard
        for leave in department_requests:
            if not leave.hod_viewed:
                leave.hod_viewed = True
                leave.hod_viewed_faculty_leave = True
                leave.hod_viewed_faculty_leave_at = timezone.now()
                leave.save(update_fields=["hod_viewed", "hod_viewed_faculty_leave", "hod_viewed_faculty_leave_at"])

        # HOD's own leave applications
        my_own_leaves = LeaveRequest.objects.filter(
            user=user,
            ).filter(
            Q(to_date__gte=current_date) |  # ✅ Keep this for regular leaves
            Q(
                Q(leave_type='EL') & 
                Q(created_at__gte=one_day_ago)  # ✅ ADD TIME LIMIT
            )
            ).order_by("-created_at")

        pending_requests = department_requests
        # Check for rejected leaves for HOD
        rejected_leaves = LeaveRequest.objects.filter(
            user=user,  # HOD's own leaves
            principal_approved="rejected",  # Check if principal rejected
            rejection_action_taken=False
        ).order_by("-created_at")
        
        if rejected_leaves.exists():
            rejected_leave = rejected_leaves.first()
            rejected_leave_info = {
                'leave_id': rejected_leave.id,
                'from_date': str(rejected_leave.from_date),
                'to_date': str(rejected_leave.to_date),
                'rejection_reason': rejected_leave.rejection_reason,
                'rejected_by': rejected_leave.rejected_by
            }


    # 5) FACULTY VIEW
    # 5) FACULTY VIEW
    else:
        one_day_ago = timezone.now() - timedelta(hours=24)
        # Faculty's own leave applications
        pending_requests = LeaveRequest.objects.filter(
            user=user,
            ).filter(
            Q(to_date__gte=current_date) |  # ✅ Keep this for regular leaves
            Q(
                Q(leave_type='EL') & 
                Q(created_at__gte=one_day_ago)  # ✅ ADD TIME LIMIT
            )
            ).order_by("-created_at")
        my_own_leaves = None
        
        # Check for rejected leaves that need user action
        rejected_leaves = LeaveRequest.objects.filter(
            user=user,
            needs_user_action=True,
            rejection_action_taken=False
        ).order_by("-created_at")
        
        rejected_leave_info = None
        if rejected_leaves.exists():
            rejected_leave = rejected_leaves.first()
            rejected_leave_info = {
                'leave_id': rejected_leave.id,
                'from_date': str(rejected_leave.from_date),
                'to_date': str(rejected_leave.to_date),
                'rejection_reason': rejected_leave.rejection_reason,
                'rejected_by': rejected_leave.rejected_by
            }
        for leave in pending_requests:
            if leave.principal_approved == 'rejected' and not leave.show_rejection_reason_to_faculty:
                leave.show_rejection_reason_to_faculty = True
                leave.save(update_fields=['show_rejection_reason_to_faculty'])

    # 7) Female check for maternity leave
    is_female = str(user.gender).strip().upper() in ["F", "FEMALE"]

    # 8) Get approved leaves
    approved_leaves = LeaveRequest.objects.filter(
        user=user,
        current_status__in=['approved', 'auto_approved']
    )

    # Get all active leave types from database
    all_leave_types_db = LeaveType.objects.filter(is_active=True).order_by('code')
    leave_type_names = {}

    # Filter leave types based on user's gender
    available_leave_types = []
    for lt in all_leave_types_db:
        leave_type_names[lt.code.upper()] = lt.name
        
        # Check if this leave type is applicable to user based on gender
        if lt.gender_specific == 'any':
            available_leave_types.append(lt)
        elif lt.gender_specific == 'female' and user.gender == 'Female':
            available_leave_types.append(lt)
        elif lt.gender_specific == 'male' and user.gender == 'Male':
            available_leave_types.append(lt)

    # Calculate remaining leaves for EACH leave type
    leave_type_remaining = []
    for lt in available_leave_types:
        # Get leaves taken this year for this type
        current_year = timezone.now().year
        leaves_taken = approved_leaves.filter(
            leave_type=lt.code,
            from_date__year=current_year
        ).aggregate(total=Sum('no_of_days'))['total'] or 0
        
        # Calculate remaining
        if lt.has_annual_limit and lt.annual_limit_days > 0:
            remaining = max(0, lt.annual_limit_days - leaves_taken)
            total_limit = lt.annual_limit_days
        else:
            # For leave types without annual limit, show as unlimited
            remaining = "Unlimited"
            total_limit = "Unlimited"
            leaves_taken = leaves_taken  # Still show taken count
        
        leave_type_remaining.append({
            'code': lt.code,
            'name': lt.name,
            'taken': leaves_taken,
            'remaining': remaining,
            'total_limit': total_limit,
            'color': lt.get_card_color(),
            'has_limit': lt.has_annual_limit,
        })

    # Calculate total remaining for the old badge (backward compatibility)
    remaining_leaves = 0
    for lt_rem in leave_type_remaining:
        if isinstance(lt_rem['remaining'], int):
            remaining_leaves += lt_rem['remaining']
        elif lt_rem['remaining'] == "Unlimited":
            # For unlimited leaves, add a large number or handle differently
            remaining_leaves += 999  # Or whatever makes sense for your UI
    # 🔴 UPDATED: Calculate approved leaves count for each type using current_status
    approved_leave_counts = {}
    leave_cards_data = []  # We'll store all card data here

    # Get current balances from JSON field
    current_balances = user.leave_balances if user.leave_balances else {}

    for lt in available_leave_types:  # Use available_leave_types instead of all_leave_types_db
        code = lt.code.upper()
        
        # Get approved count from leave requests
        count = approved_leaves.filter(leave_type=code).aggregate(
            total=Sum('no_of_days')
        )['total'] or 0
        approved_leave_counts[code] = count
        
        # Get current balance from JSON field
        current_balance = current_balances.get(code, 0)

        # Get color from model (dynamic)
        card_color = lt.get_card_color()
        
        leave_cards_data.append({
            'name': lt.name,
            'code': code,
            'count': count,
            'balance': current_balance,  # Add current balance
            'color': card_color
        })

    # Get LOP balance
    # Calculate actual LOP leaves from rejected leaves
    # This should be outside the leave_type_remaining loop
    lop_leaves = 0

    # For regular users, get LOP from rejected leaves
    if user_role not in ["hod", "principal", "superadmin"]:
        # Count LOP leaves from rejected leaves where action was taken as LOP
        lop_queryset = LeaveRequest.objects.filter(
            user=user,
            rejection_action='take_leave',
            rejection_action_taken=True
        )
        lop_leaves = lop_queryset.aggregate(total=Sum('no_of_days'))['total'] or 0
    else:
        # For HOD/Principal, they don't have LOP leaves themselves
        # But if you want to show LOP from their own rejected leaves:
        lop_queryset = LeaveRequest.objects.filter(
            user=user,
            rejection_action='take_leave',
            rejection_action_taken=True
        )
        lop_leaves = lop_queryset.aggregate(total=Sum('no_of_days'))['total'] or 0

    # If you want to use the stored balance as backup, you can do:
    if lop_leaves == 0:
        lop_leaves = current_balances.get('LOP', 0)

    # 10) Send to template
    return render(
        request,
        "dashboard.html",
        {
            "user": user,
            "pending_requests": pending_requests,
            "my_own_leaves": my_own_leaves,
            "show_maternity": is_female,
            "user_role": user_role,
            "rejected_leave_info": rejected_leave_info,
            "remaining_leaves": remaining_leaves,
            "lop_leaves": lop_leaves,
            "approved_leave_counts": approved_leave_counts,
            "leave_type_names": leave_type_names,  # ADD THIS LINE
            "available_leave_types": available_leave_types,  # ADD THIS LINE
            "leave_cards_data": leave_cards_data,  # Pass the prepared data
            "leave_type_remaining": leave_type_remaining,  # ADD THIS LINE - NEW DATA
        },
    )


def approve_leave(request, leave_id):
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in.")
        return redirect("login")

    try:
        user = UserDetail.objects.get(userid=userid)
        leave = LeaveRequest.objects.select_related('user').get(id=leave_id)
    except (UserDetail.DoesNotExist, LeaveRequest.DoesNotExist):
        messages.error(request, "Invalid request.")
        return redirect("dashboard")

    user_role = (user.role or "").strip().lower()
    action_type = request.POST.get('action_type', '')
    # ✅ HOD can only add remarks, not approve
    # ✅ HOD can forward or forward with remarks
    # ✅ HOD can forward or forward with remarks
    if user_role == "hod":
        if leave.user.department != user.department:
            messages.error(request, "You can only view leaves from your department.")
            return redirect("departmental_approvals")

        if leave.user_id == user.id:
            messages.error(request, "You cannot process your own leave.")
            return redirect("departmental_approvals")
        
        # Check if HOD can still take action
        if not leave.can_hod_take_action():
            messages.error(request, "You have already taken action on this leave.")
            return redirect("departmental_approvals")
        
        if action_type == 'forward_with_remarks':
            hod_remarks = request.POST.get('hod_remarks', '')
            leave.hod_remarks = hod_remarks
            leave.hod_responded = True
            leave.hod = user
            leave.hod_approved = "approved"  # HOD approves
            leave.forwarded_with_remarks = True
            leave.hod_action_taken = True
            leave.current_status = 'remarks'  # Update status
            leave.forwarded_to_principal = True
            leave.save()
            messages.success(request, "Leave forwarded with remarks successfully.")
        elif action_type == 'forward':
            # Regular forward
            leave.hod_responded = True
            leave.hod = user
            leave.hod_approved = "approved"
            leave.hod_action_taken = True
            leave.current_status = 'forwarded'  # Update status
            leave.forwarded_to_principal = True
            leave.save()
            messages.success(request, "Leave forwarded to Principal successfully.")
        
        return redirect("departmental_approvals")
        # ... rest of the function ...

    # ✅ Only PRINCIPAL can approve/reject
    # ✅ Only PRINCIPAL can approve/reject
    elif user_role == "principal":
        if action_type == 'approve':
            with transaction.atomic():
                leave = LeaveRequest.objects.select_for_update().get(id=leave.id)

                if leave.principal_approved != "approved":
                    lt = (leave.leave_type or "").strip().upper()
                    applicant = leave.user
                    days = abs(leave.no_of_days)

                    # Check if leave type exists in database
                    try:
                        leave_type_obj = LeaveType.objects.get(code=lt)
                        
                        # 🔹 Increase leave balance - DYNAMIC
                        # Check if the field exists in UserDetail model
                        if leave_type_obj.balance_impact == 'deducts_balance':
                            # Add balance back to user (since leave is approved)
                            applicant.add_to_balance(lt, days)
                            applicant.save()
                            
                    except LeaveType.DoesNotExist:
                        messages.error(request, f"Invalid leave type: {lt}")
                        return redirect("dashboard")

                    # ✅ Save approval - UPDATE THESE LINES
                    leave.principal = user
                    leave.principal_approved = "approved"
                    leave.principal_action_taken = True
                    leave.current_status = 'approved'  # Make sure this is set
                    leave.show_rejection_reason_to_faculty = False  # Clear rejection flag
                    leave.needs_user_action = False  # Clear user action flag
                    leave.no_of_days = days
                    leave.save()  # This will trigger the save() method in model

            messages.success(request, "Leave approved successfully.")
        elif action_type == 'reject':  # Add this case if missing
            # This should be handled by separate reject_leave function
            pass
        elif action_type == 'view':
            # Just view (no action)
            leave.principal_viewed_faculty_leave = True
            leave.principal_viewed_faculty_leave_at = timezone.now()
            leave.current_status = 'viewed_by_principal'  # Update status
            leave.save()
            messages.info(request, "Leave marked as viewed.")
        
        return redirect("departmental_approvals")

    # Faculty cannot approve leaves
    messages.error(request, "You are not authorized to approve leaves.")
    return redirect("dashboard")



def reject_leave(request, leave_id):
    if request.method == 'POST':
        userid = request.session.get("userid")
        if not userid:
            return JsonResponse({
                'status': 'error', 
                'message': 'You must be logged in.'
            }, status=401)

        try:
            user = UserDetail.objects.get(userid=userid)
            leave = get_object_or_404(LeaveRequest, id=leave_id)
        except (UserDetail.DoesNotExist, LeaveRequest.DoesNotExist):
            return JsonResponse({
                'status': 'error',
                'message': 'Invalid request.'
            }, status=400)

        user_role = (user.role or "").strip().lower()
        
        # ✅ Only PRINCIPAL can reject leaves
        if user_role == "principal":
            rejection_reason = request.POST.get('rejection_reason', '').strip()
            
            if not rejection_reason:
                return JsonResponse({
                    'status': 'error',
                    'message': 'Please provide a rejection reason.'
                }, status=400)
            
            leave.principal_approved = "rejected"
            leave.rejection_reason = rejection_reason
            leave.rejected_by = "Principal"
            leave.needs_user_action = True
            leave.rejection_action_taken = False
            leave.show_rejection_reason_to_faculty = True  # ✅ Show reason to faculty
            leave.principal = user
            leave.principal_action_taken = True  # Mark Principal action taken
            leave.current_status = 'rejected'  # ✅ IMPORTANT: Set current status to rejected
            leave.save()  # This will trigger the model's save() method
            
            return JsonResponse({
                'status': 'success',
                'message': 'Leave rejected successfully.',
                'redirect': reverse('departmental_approvals')
            })
        
        # HOD cannot reject leaves
        elif user_role == "hod":
            return JsonResponse({
                'status': 'error',
                'message': 'HOD can only add remarks, not reject leaves.'
            }, status=403)
        
        else:
            return JsonResponse({
                'status': 'error',
                'message': 'You are not authorized to reject leaves.'
            }, status=403)
    
    return JsonResponse({
        'status': 'error',
        'message': 'Invalid request method.'
    }, status=405)


def handle_rejection(request, leave_id):
    if request.method == 'POST':
        userid = request.session.get("userid")
        if not userid:
            return JsonResponse({
                'status': 'error', 
                'message': 'You must be logged in.'
            }, status=401)

        try:
            user = UserDetail.objects.get(userid=userid)
            leave = get_object_or_404(LeaveRequest, id=leave_id)
        except (UserDetail.DoesNotExist, LeaveRequest.DoesNotExist):
            return JsonResponse({
                'status': 'error',
                'message': 'Invalid request.'
            }, status=400)

        action = request.POST.get('action')
        
        if action == 'take_leave':
            try:
                with transaction.atomic():
                    # Update user's LOP count
                    user.LOP += leave.no_of_days
                    user.save()
                    
                    # ✅ Use direct update to bypass model's save() method
                    LeaveRequest.objects.filter(id=leave_id).update(
                        processed_as_lop=True,
                        needs_user_action=False,
                        rejection_action_taken=True,
                        rejection_action='take_leave',
                        # Keep all status fields as rejected
                        current_status='rejected',
                        principal_approved='rejected',
                        superadmin_approved='rejected' if leave.user.role.lower() == 'principal' else F('superadmin_approved'),
                        updated_at=timezone.now()
                    )
                    
                    return JsonResponse({
                        'status': 'success',
                        'message': f'{leave.no_of_days} days have been marked as Loss of Pay.',
                        'redirect': reverse('dashboard')
                    })
            except Exception as e:
                return JsonResponse({
                    'status': 'error',
                    'message': f'Error processing Loss of Pay: {str(e)}'
                }, status=500)
                
        elif action == 'ignore':
            # ✅ Use direct update to bypass model's save() method
            LeaveRequest.objects.filter(id=leave_id).update(
                needs_user_action=False,
                rejection_action_taken=True,
                rejection_action='ignore',
                # Keep all status fields as rejected
                current_status='rejected',
                principal_approved='rejected',
                superadmin_approved='rejected' if leave.user.role.lower() == 'principal' else F('superadmin_approved'),
                updated_at=timezone.now()
            )
                
            return JsonResponse({
                'status': 'success',
                'message': 'Leave rejection has been acknowledged.',
                'redirect': reverse('dashboard')
            })

        else:
            return JsonResponse({
                'status': 'error',
                'message': 'Invalid action.'
            }, status=400)
    
    return JsonResponse({
        'status': 'error',
        'message': 'Invalid request method.'
    }, status=405)
def apply_leave(request):
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in.")
        return redirect("login")

    try:
        user = UserDetail.objects.get(userid=userid)
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("login")

    if request.method == "POST":
        leave_type = request.POST.get("leave_type")
        from_date = request.POST.get("from_date")
        to_date = request.POST.get("to_date")
        reason = request.POST.get("reason")
        no_of_days = abs(int(request.POST.get("no_of_days", 0)))  # ✅ ensure positive

        leave = LeaveRequest(
            user=user,
            leave_type=leave_type,
            from_date=from_date,
            to_date=to_date,
            reason=reason,
            no_of_days=no_of_days
        )

        # ✅ If Principal applies
        if user.role.lower() == "principal":
            leave.principal_approved = LeaveRequest.APPROVED
            leave.hod_approved = "skipped"  # bypass HOD

            # 🔹 Deduct balance - DYNAMIC BASED ON LEAVE TYPE CODE
            lt = leave_type.upper()

            # Get the leave type from database to check if it exists
            try:
                leave_type_obj = LeaveType.objects.get(code=lt)
                
                # Update the corresponding field based on leave type code
                # This assumes your UserDetail model has fields named after leave type codes
                if hasattr(user, lt):
                    current_value = getattr(user, lt)
                    setattr(user, lt, current_value + no_of_days)
                else:
                    # If field doesn't exist, create a default handling
                    messages.error(request, f"Leave type '{lt}' not configured in system.")
                    return redirect("dashboard")
                    
            except LeaveType.DoesNotExist:
                messages.error(request, f"Invalid leave type: {leave_type}")
                return redirect("dashboard")

            user.save()

            messages.success(request, f"Leave applied successfully for {no_of_days} days. Balance updated.")

        else:
            # Faculty/HOD flow
            leave.hod_approved = LeaveRequest.PENDING
            leave.principal_approved = LeaveRequest.PENDING
            messages.success(request, "Leave request submitted and awaiting approval.")

        leave.save()
        return redirect("dashboard")

    return render(request, "apply_leave.html", {"user": user})

logger = logging.getLogger(__name__)

def forward_leave(request, leave_id):
    # Get the leave request or return 404 if not found
    leave = get_object_or_404(LeaveRequest, id=leave_id)
    
    if request.method == 'POST':
        # Add your forwarding logic here
        # Example: Update status based on your model structure
        if leave.hod_approved == 'pending':
            leave.hod_approved = 'approved'  # or whatever your forwarding logic is
        elif leave.principal_approved == 'pending':
            leave.principal_approved = 'approved'
            
        leave.save()
        messages.success(request, 'Leave application forwarded successfully!')
        return redirect('dashboard')  # Redirect to appropriate page
    
    # If GET request, show forwarding form/page
    return render(request, 'forward_leave.html', {'leave': leave})

@require_POST
@csrf_exempt
def cancel_leave(request, leave_id):
    userid = request.session.get("userid")
    if not userid:
        return JsonResponse({
            'status': 'error', 
            'message': 'Your session has expired. Please log in again.'
        }, status=401)
    
    try:
        user = UserDetail.objects.get(userid=userid)
        leave = LeaveRequest.objects.get(id=leave_id, user=user)
        
        # CHECK IF CANCELLATION IS ALLOWED
        if not leave.can_update_cancel:
            return JsonResponse({
                'status': 'error', 
                'message': 'Cannot cancel leave that has already been processed.'
            })
        
        leave.delete()
        
        return JsonResponse({'status': 'success', 'message': 'Leave application cancelled successfully.'})
        
    except LeaveRequest.DoesNotExist:
        return JsonResponse({'status': 'error', 'message': 'Leave application not found.'})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)})
 
@csrf_exempt
def keep_alive(request):
    """Simple view to keep session alive"""
    return JsonResponse({'status': 'alive'})

def reports_view(request):
    # 1) Check login
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in to view reports.")
        return redirect("login")

    # 2) Fetch user
    try:
        user = UserDetail.objects.get(userid=userid)
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("login")

    # Get filter parameters from request (GET method)
    year = request.GET.get('year', '')
    month = request.GET.get('month', '')
    show_approved = request.GET.get('approved', 'false') == 'true'
    show_rejected = request.GET.get('rejected', 'false') == 'true'
    total_leaves = 0
    approved_leaves = 0
    rejected_leaves = 0
    leave_history = LeaveRequest.objects.none() 
    leave_type_counts = []
    # 🔥🔥🔥 Only fetch data if AT LEAST A YEAR is selected
    if year and year != "all":
        # If no status selected, default to showing approved
        if not show_approved and not show_rejected:
            show_approved = True

        # Start with all leaves for this user
        leave_queryset = LeaveRequest.objects.filter(user=user).order_by("-from_date")
        
        # Apply year filter
        if year and year != "all":
            leave_queryset = leave_queryset.filter(from_date__year=int(year))
        
        # Apply month filter
        if month and month != "all":
            leave_queryset = leave_queryset.filter(from_date__month=int(month))
        
        # Apply status filters
        status_filters = Q()
        if show_approved:
            # Include both 'approved' and 'auto_approved' statuses
            status_filters |= Q(current_status__in=['approved', 'auto_approved'])
        if show_rejected:
            status_filters |= Q(current_status='rejected')
        
        # Apply the status filter
        if show_approved or show_rejected:
            leave_queryset = leave_queryset.filter(status_filters)
        
        # Get filtered leave history
        leave_history = leave_queryset
        
        # Calculate statistics based on filtered data
        total_leaves = leave_history.count()
        
        # Approved leaves (both HOD and Principal approved)
        approved_leaves = leave_history.filter(
            current_status__in=['approved', 'auto_approved']
        ).count()
        
        # Rejected leaves (either HOD or Principal rejected)
        rejected_leaves = leave_history.filter(
            current_status='rejected'
        ).count()
    
    # Define all possible leave types from your database
    # First, get all distinct leave types that exist in the database
    existing_leave_types = LeaveRequest.objects.filter(user=user)\
        .values_list('leave_type', flat=True)\
        .distinct()
    
    # Get active leave types from database
    all_leave_types_db = LeaveType.objects.filter(is_active=True).order_by('code')
    
    # Calculate counts by leave type for the table
    leave_type_counts = []

    # 1. Process regular leave types from database
    for leave_type in all_leave_types_db:
        # 🔥 FIX: Check if leave_history is a QuerySet or empty list
        if isinstance(leave_history, list) and len(leave_history) == 0:
            # If it's an empty list, use empty queryset
            type_queryset = LeaveRequest.objects.none()
        else:
            # If it's a QuerySet, filter it
            type_queryset = leave_history.filter(leave_type=leave_type.code)
        
        # Get leave type name from the database object
        type_name = leave_type.name
        
        # Count approved leaves for this type
        approved_count = type_queryset.filter(
            current_status__in=['approved', 'auto_approved']
        ).count()
        
        # Count rejected leaves for this type
        rejected_count = type_queryset.filter(
            current_status='rejected'
        ).count()
        
        # Total count for this type
        total_count = approved_count + rejected_count
        
        # Get detailed leaves for this type
        detailed_leaves = []
        for leave in type_queryset:
            # Determine status
            if leave.current_status in ['approved', 'auto_approved']:
                status = 'approved'
            elif leave.current_status == 'rejected':
                status = 'rejected'
            else:
                status = 'pending'
            
            detailed_leaves.append({
                'id': leave.id,
                'from_date': leave.from_date.strftime('%d-%m-%Y'),
                'to_date': leave.to_date.strftime('%d-%m-%Y'),
                'no_of_days': leave.no_of_days,
                'reason': leave.reason,
                'status': status,
                'current_status': leave.current_status,
                'applied_on': leave.created_at.strftime('%d-%m-%Y')
            })
        
        leave_type_counts.append({
            'type': leave_type.code,
            'type_name': type_name,
            'total': total_count,
            'approved': approved_count,
            'rejected': rejected_count,
            'leaves': detailed_leaves
        })
    
    # 2. Process Loss of Pay (LOP) leaves
    # Get leaves that were taken as Loss of Pay after rejection
    lop_queryset = leave_history.filter(
        Q(rejection_action='take_leave') | Q(processed_as_lop=True)
    ).distinct()
    
    # Count LOP leaves
    lop_approved = 0  # LOP is never approved
    lop_rejected = lop_queryset.count()
    lop_total = lop_rejected
    
    lop_detailed_leaves = []
    for leave in lop_queryset:
        lop_detailed_leaves.append({
            'id': leave.id,
            'from_date': leave.from_date.strftime('%d-%m-%Y'),
            'to_date': leave.to_date.strftime('%d-%m-%Y'),
            'no_of_days': leave.no_of_days,
            'reason': leave.reason or 'Taken as Loss of Pay',
            'status': 'rejected',
            'current_status': 'rejected',
            'applied_on': leave.created_at.strftime('%d-%m-%Y')
        })
    
    # Add LOP to leave_type_counts
    leave_type_counts.append({
        'type': 'LOP',
        'type_name': 'Loss of Pay',
        'total': lop_total,
        'approved': lop_approved,
        'rejected': lop_rejected,
        'leaves': lop_detailed_leaves,
        'type_color': '#dc3545',  # Red color for LOP
        'secondary_color': '#f8d7da'
    })
    
    # Get all leave types including LOP for the template
    all_leave_types = list(all_leave_types_db.values_list('code', flat=True))
    all_leave_types.append('LOP')  # Add LOP to the list
    
    # Get distinct years from leave requests for dropdown
    # Using annotation to extract year
    years_query = LeaveRequest.objects.filter(user=user)\
        .annotate(year=ExtractYear('from_date'))\
        .values('year')\
        .distinct()\
        .order_by('-year')
    
    years = [item['year'] for item in years_query]
    
    # Add current year if not present
    current_year = datetime.now().year
    if current_year not in years:
        years.append(current_year)
    
    # Sort years in descending order
    years.sort(reverse=True)
    
    # Months for dropdown
    months = [
        {'value': 'all', 'name': 'All Months'},
        {'value': '1', 'name': 'January'},
        {'value': '2', 'name': 'February'},
        {'value': '3', 'name': 'March'},
        {'value': '4', 'name': 'April'},
        {'value': '5', 'name': 'May'},
        {'value': '6', 'name': 'June'},
        {'value': '7', 'name': 'July'},
        {'value': '8', 'name': 'August'},
        {'value': '9', 'name': 'September'},
        {'value': '10', 'name': 'October'},
        {'value': '11', 'name': 'November'},
        {'value': '12', 'name': 'December'},
    ]
    
    # For debugging - print counts to console
    print(f"Total leaves: {total_leaves}")
    print(f"Approved leaves: {approved_leaves}")
    print(f"Rejected leaves: {rejected_leaves}")
    for item in leave_type_counts:
        print(f"{item['type']}: Total={item['total']}, Approved={item['approved']}, Rejected={item['rejected']}")
        # 🔥🔥🔥 Check if this is initial page load (no filters selected)
    is_initial_load = not (year or month or show_approved or show_rejected)
    # Prepare context
    context = {
        "user": user,
        "leave_history": leave_history,
        "total_leaves": total_leaves,
        "approved_leaves": approved_leaves,
        "rejected_leaves": rejected_leaves,
        "leave_type_counts": leave_type_counts,
        "years": years,
        "months": months,
        "all_leave_types": all_leave_types,
        "selected_year": year if year else "all",
        "selected_month": month if month else "all",
        "show_approved": show_approved,
        "show_rejected": show_rejected,
        "is_initial_load": is_initial_load,  # 🔥🔥🔥 ADD THIS LINE
    }
    
    # If it's an AJAX request, return JSON
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({
            'success': True,
            'total_leaves': total_leaves,
            'approved_leaves': approved_leaves,
            'rejected_leaves': rejected_leaves,
            'leave_type_counts': leave_type_counts,
        })
    
    return render(request, "reports.html", context)

def get_leave_type_name(leave_type_code):
    """Convert leave type code to full name - FROM DATABASE"""
    try:
        leave_type_obj = LeaveType.objects.get(code=leave_type_code.upper())
        return leave_type_obj.name
    except LeaveType.DoesNotExist:
        # Fallback for LOP or other special types
        if leave_type_code.upper() == 'LOP' or leave_type_code.upper() == 'LOSS OF PAY':
            return 'Loss of Pay'
        return leave_type_code

# API to get leave details for a specific type
def get_leave_details(request, leave_type):
    # Check login
    userid = request.session.get("userid")
    if not userid:
        return JsonResponse({'error': 'Not authenticated'}, status=401)
    
    try:
        user = UserDetail.objects.get(userid=userid)
    except UserDetail.DoesNotExist:
        return JsonResponse({'error': 'User not found'}, status=404)
    
    # Get filter parameters
    year = request.GET.get('year', '')
    month = request.GET.get('month', '')
    show_approved = request.GET.get('approved', 'false') == 'true'
    show_rejected = request.GET.get('rejected', 'false') == 'true'
    
    # ========== SPECIAL HANDLING FOR LOSS OF PAY ==========
    if leave_type.upper() in ['LOP', 'LOSS OF PAY', 'LOSS-OF-PAY']:
        # Get LOP leaves specifically
        leave_queryset = LeaveRequest.objects.filter(
            user=user,
            rejection_action='take_leave'  # Leaves taken as LOP
        )
        
        # Apply filters
        if year and year != "all":
            leave_queryset = leave_queryset.filter(from_date__year=int(year))
        
        if month and month != "all":
            leave_queryset = leave_queryset.filter(from_date__month=int(month))
        
        # Apply status filters (LOP is always rejected)
        status_filters = Q()
        if show_approved:
            status_filters |= Q(current_status__in=['approved', 'auto_approved'])
        if show_rejected:
            status_filters |= Q(current_status='rejected')
        
        if show_approved or show_rejected:
            leave_queryset = leave_queryset.filter(status_filters)
        
        detailed_leaves = []
        for leave in leave_queryset:
            detailed_leaves.append({
                'id': leave.id,
                'from_date': leave.from_date.strftime('%d-%m-%Y'),
                'to_date': leave.to_date.strftime('%d-%m-%Y'),
                'no_of_days': leave.no_of_days,
                'reason': leave.reason or 'Taken as Loss of Pay',
                'status': 'rejected',  # LOP is always rejected
                'applied_on': leave.created_at.strftime('%d-%m-%Y'),
                'hod_status': leave.hod_approved,
                'principal_status': leave.principal_approved,
                'current_status': 'rejected',
                'remarks': 'Taken as Loss of Pay'
            })
        
        return JsonResponse({
            'success': True,
            'leave_type': 'LOSS OF PAY',
            'leave_type_name': 'Loss of Pay',
            'count': len(detailed_leaves),
            'leaves': detailed_leaves
        })
    
    # ========== REGULAR LEAVE TYPES ==========
    # Start with leaves for this user and type
    leave_queryset = LeaveRequest.objects.filter(user=user, leave_type=leave_type).order_by("-from_date")
    
    # Apply year filter
    if year and year != "all":
        leave_queryset = leave_queryset.filter(from_date__year=int(year))
    
    # Apply month filter
    if month and month != "all":
        leave_queryset = leave_queryset.filter(from_date__month=int(month))
    
    # Apply status filters
    status_filters = Q()
    if show_approved:
        status_filters |= Q(current_status__in=['approved', 'auto_approved'])  # 🔥 FIXED
    if show_rejected:
        status_filters |= Q(current_status='rejected')  # 🔥 FIXED

    # Apply the status filter
    if show_approved or show_rejected:
        leave_queryset = leave_queryset.filter(status_filters)
    
    # Prepare detailed leaves
    detailed_leaves = []
    for leave in leave_queryset:
        # 🔥 FIX: Use current_status instead
        if leave.current_status in ['approved', 'auto_approved']:
            status = 'approved'
        elif leave.current_status == 'rejected':
            status = 'rejected'
        else:
            status = 'pending'
        detailed_leaves.append({
            'id': leave.id,
            'from_date': leave.from_date.strftime('%d-%m-%Y'),
            'to_date': leave.to_date.strftime('%d-%m-%Y'),
            'no_of_days': leave.no_of_days,
            'reason': leave.reason,
            'status': status,  # 🔴 FIXED
            'applied_on': leave.created_at.strftime('%d-%m-%Y'),
            'hod_status': leave.hod_approved,
            'principal_status': leave.principal_approved,
            'current_status': leave.current_status,  # Add this
            'remarks': leave.remarks if hasattr(leave, 'remarks') else ''
        })
    
    return JsonResponse({
        'success': True,
        'leave_type': leave_type,
        'leave_type_name': get_leave_type_name(leave_type),
        'count': len(detailed_leaves),
        'leaves': detailed_leaves
    })
def calculate_leave_counts(user, leaves_query, all_leave_types):
    """
    Helper function to calculate leave counts for any user
    Returns: list of leave counts and total
    """
    # Get approved leaves
    approved_leaves = LeaveRequest.objects.filter(
        leaves_query,
        current_status__in=['approved', 'auto_approved']
    )
    
    leave_counts_list = []
    
    for lt in all_leave_types:
        # Check gender restrictions
        if lt.gender_specific != 'any':
            if lt.gender_specific == 'female' and user.gender != 'Female':
                leave_count = 0
            elif lt.gender_specific == 'male' and user.gender != 'Male':
                leave_count = 0
            else:
                leave_count = approved_leaves.filter(leave_type=lt.code).aggregate(
                    total=Sum('no_of_days')
                )['total'] or 0
        else:
            leave_count = approved_leaves.filter(leave_type=lt.code).aggregate(
                total=Sum('no_of_days')
            )['total'] or 0
        
        leave_counts_list.append({
            'code': lt.code,
            'name': lt.name,
            'count': leave_count,
            'gender_specific': lt.gender_specific
        })
    
    # Calculate total
    total_leaves = sum(item['count'] for item in leave_counts_list)
    
    # Count loss of pay
    loss_of_pay = LeaveRequest.objects.filter(
        leaves_query,
        rejection_action='take_leave',
        rejection_action_taken=True
    ).aggregate(total=Sum('no_of_days'))['total'] or 0
    
    return {
        'leave_counts_list': leave_counts_list,
        'total_leaves': total_leaves,
        'loss_of_pay': loss_of_pay
    }
# Alternative: Using aggregate queries for better performance
def get_leave_counts_aggregated(user, year=None, month=None, show_approved=True, show_rejected=True):
    """Get leave counts using aggregation for better performance"""
    
    # Start with base queryset
    queryset = LeaveRequest.objects.filter(user=user)
    
    # Apply filters
    if year and year != "all":
        queryset = queryset.filter(from_date__year=int(year))
    
    if month and month != "all":
        queryset = queryset.filter(from_date__month=int(month))
    
    status_filters = Q()
    if show_approved:
        status_filters |= Q(current_status__in=['approved', 'auto_approved'])  # 🔥 FIXED
    if show_rejected:
        status_filters |= Q(current_status='rejected')  # 🔥 FIXED
    
    if show_approved or show_rejected:
        queryset = queryset.filter(status_filters)
    
    # Aggregate by leave_type
    results = queryset.values('leave_type').annotate(
        total_count=Count('id'),
        approved_count=Count('id', filter=Q(current_status__in=['approved', 'auto_approved'])),  # 🔥 FIXED
        rejected_count=Count('id', filter=Q(current_status='rejected'))  # 🔥 FIXED
    ).order_by('leave_type')
    
    # Get all leave types from database
    all_leave_types_db = LeaveType.objects.filter(is_active=True).order_by('code')
    leave_type_counts = []

    for leave_type_obj in all_leave_types_db:
        # Find matching result
        match = next((item for item in results if item['leave_type'] == leave_type_obj.code), None)
        
        if match:
            leave_type_counts.append({
                'type': leave_type_obj.code,
                'type_name': leave_type_obj.name,  # Use database name
                'total': match['total_count'],
                'approved': match['approved_count'],
                'rejected': match['rejected_count']
            })
        else:
            leave_type_counts.append({
                'type': leave_type_obj.code,
                'type_name': leave_type_obj.name,  # Use database name
                'total': 0,
                'approved': 0,
                'rejected': 0
            })
    
    return leave_type_counts

def department_reports(request):
    # Check if user is logged in and is HOD
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in to view department reports.")
        return redirect("login")
    
    try:
        user = UserDetail.objects.get(userid=userid)
        user_role = (user.role or "").strip().lower()
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("login")
    
    # Only HOD can access department reports
    if user_role != "hod":
        messages.error(request, "You are not authorized to view department reports.")
        return redirect("dashboard")
    
    # Initialize variables
    show_data = False
    filter_warning = None
    show_validation_message = True
    
        # Get filter parameters
    search_filter = request.GET.get('search', '')

    # Get gender as checkboxes (can select both)
    gender_male = request.GET.get('gender_male', 'false') == 'true'
    gender_female = request.GET.get('gender_female', 'false') == 'true'

    # Get year and month
    year_filter = request.GET.get('year', '')
    month_list = request.GET.getlist('month')  # MULTIPLE months

    # Get status filters
    show_approved = request.GET.get('approved', 'false') == 'true'
    show_rejected = request.GET.get('rejected', 'false') == 'true'
    show_pending = request.GET.get('pending', 'false') == 'true'
    
    # Build gender filter list
    selected_genders = []
    if gender_male:
        selected_genders.append('Male')
    if gender_female:
        selected_genders.append('Female')
    
    # Check if search is being used (search works independently)
    search_used = bool(search_filter)
    
    # Check if year is selected
    year_selected = bool(year_filter)
    
    # Check if any status is selected
    status_selected = show_approved or show_rejected or show_pending
    
    # Check if any gender is selected
    gender_selected = bool(selected_genders)

    # Check if any month is selected
    month_selected = bool(month_list)
    
    # Determine if we should show data
    if search_used:
        # Search works independently - show data immediately
        show_data = True
        show_validation_message = False
    elif year_selected or month_selected:
        # If year is selected, require status AND gender
        if status_selected and gender_selected:
            show_data = True
            show_validation_message = False
        else:
            show_data = False
            if not status_selected:
                filter_warning = "Please select at least one Leave Status (Approved, Rejected, or Pending)"
            if not gender_selected:
                filter_warning = "Please select at least one Gender (Male or Female)"
    else:
        # No filters selected - show message
        show_data = False
        show_validation_message = True
    
        # Get all faculty in the department (INCLUDING CLERKS as faculty)
    faculty_list = UserDetail.objects.filter(
        department=user.department
    ).filter(
        Q(role="faculty") | Q(role="clerk")  # Include clerks as faculty
    ).order_by('name')
    
    # Apply search filter independently
    if search_filter:
        faculty_list = faculty_list.filter(
            Q(name__icontains=search_filter) | 
            Q(userid__icontains=search_filter)
        )
    
    # Apply gender filter if any gender is selected AND we're not just searching
    if selected_genders and not search_used:
        faculty_list = faculty_list.filter(gender__in=selected_genders)
    
    # If there's a filter warning, show it
    if filter_warning:
        messages.warning(request, filter_warning)
    
    # ========== Prepare data for template ==========
    # Get all active leave types from database ONCE
    all_leave_types = LeaveType.objects.filter(is_active=True).order_by('code')
    
    faculty_data = []
    female_count = 0
    male_count = 0
    total_lop = 0
    total_leaves = 0
    
    # ========== NEW: Count status-based leaves ==========
    status_approved_count = 0
    status_rejected_count = 0
    status_pending_count = 0

    for faculty in faculty_list:
        # Base query for this faculty's leaves
        leaves_query = Q(user=faculty)
        
        # Only apply date filters if year is selected AND we're showing data
        if show_data and year_filter and year_filter != '':
            try:
                leaves_query &= Q(from_date__year=int(year_filter))
            except (ValueError, TypeError):
                pass

        if show_data and month_list:
            month_nums = []
            for m in month_list:
                try:
                    month_num = int(m)
                    if 1 <= month_num <= 12:
                        month_nums.append(month_num)
                except (ValueError, TypeError):
                    pass
            
            if month_nums:
                leaves_query &= Q(from_date__month__in=month_nums)
        
        # Get ALL leaves for this faculty (for status counting)
        all_faculty_leaves = LeaveRequest.objects.filter(leaves_query)
        
        # ========== NEW: Apply status filters to leaves ==========
        status_filtered_leaves = all_faculty_leaves
        
        # Create status filter conditions
        status_conditions = Q()
        if show_approved:
            status_conditions |= Q(current_status__in=['approved', 'auto_approved'])
        if show_rejected:
            status_conditions |= Q(current_status='rejected')
        if show_pending:
            status_conditions |= Q(current_status__in=['applied', 'viewed_by_hod', 'viewed_by_principal', 'forwarded', 'remarks'])
        
        # If any status filter is selected, apply it
        if show_approved or show_rejected or show_pending:
            status_filtered_leaves = all_faculty_leaves.filter(status_conditions)
        
                # ========== Calculate leave counts ==========
        leave_counts_list = []
        faculty_total_leaves = 0
        
        # Only calculate if we're showing data
        if show_data:
            # Get filtered leaves for this faculty based on selected statuses
            filtered_leaves = LeaveRequest.objects.filter(leaves_query)
            
            # Apply status filters
            status_conditions = Q()
            if show_approved:
                status_conditions |= Q(current_status__in=['approved', 'auto_approved'])
            if show_rejected:
                status_conditions |= Q(current_status='rejected')
            if show_pending:
                status_conditions |= Q(current_status__in=['applied', 'viewed_by_hod', 'viewed_by_principal', 'forwarded', 'remarks'])
            
            if show_approved or show_rejected or show_pending:
                filtered_leaves = filtered_leaves.filter(status_conditions)
            
            for lt in all_leave_types:
                # Check gender restrictions
                if lt.gender_specific != 'any':
                    if lt.gender_specific == 'female' and faculty.gender != 'Female':
                        count = 0
                    elif lt.gender_specific == 'male' and faculty.gender != 'Male':
                        count = 0
                    else:
                        # Count days for this leave type
                        count = filtered_leaves.filter(leave_type=lt.code).aggregate(
                            total=Sum('no_of_days')
                        )['total'] or 0
                else:
                    # Count days for this leave type
                    count = filtered_leaves.filter(leave_type=lt.code).aggregate(
                        total=Sum('no_of_days')
                    )['total'] or 0
                
                leave_counts_list.append({
                    'code': lt.code,
                    'name': lt.name,
                    'count': count
                })
                faculty_total_leaves += count
        else:
            # Not showing data - show 0 for all leave types
            for lt in all_leave_types:
                leave_counts_list.append({
                    'code': lt.code,
                    'name': lt.name,
                    'count': 0
                })
        
        # Loss of Pay calculation - FIXED WITH DATE FILTERS
        loss_of_pay = 0
        if show_data and (search_used or show_rejected):  # Only calculate if showing data
            # Start with LOP query
            lop_query = LeaveRequest.objects.filter(
                user=faculty,
                rejection_action='take_leave',
                rejection_action_taken=True
            )
            
            # Apply year filter if provided
            if year_filter and year_filter != '':
                try:
                    lop_query = lop_query.filter(from_date__year=int(year_filter))
                except (ValueError, TypeError):
                    pass
            
            if month_list:
                month_nums = []
                for m in month_list:
                    try:
                        month_num = int(m)
                        if 1 <= month_num <= 12:
                            month_nums.append(month_num)
                    except (ValueError, TypeError):
                        pass
                
                if month_nums:
                    leaves = leaves.filter(from_date__month__in=month_nums)
            
            loss_of_pay = lop_query.aggregate(total=Sum('no_of_days'))['total'] or 0
        
        # Update totals
        total_leaves += faculty_total_leaves
        total_lop += loss_of_pay
        
        for faculty in faculty_list:  # This should be the ORIGINAL faculty_list before filtering
            if faculty.gender == 'Female':
                female_count += 1
            elif faculty.gender == 'Male':
                male_count += 1
        
        # ========== NEW: Count status-based leaves for summary ==========
        if show_approved:
            status_approved_count += status_filtered_leaves.filter(
                current_status__in=['approved', 'auto_approved']
            ).count()
        if show_rejected:
            status_rejected_count += status_filtered_leaves.filter(
                current_status='rejected'
            ).count()
        if show_pending:
            status_pending_count += status_filtered_leaves.filter(
                current_status__in=['applied', 'viewed_by_hod', 'viewed_by_principal', 'forwarded', 'remarks']
            ).count()
        
        faculty_data.append({
            'name': faculty.name,
            'userid': faculty.userid,
            'gender': faculty.gender,
            'department': faculty.department,
            'leave_counts_list': leave_counts_list,
            'loss_of_pay': loss_of_pay,
            'total_leaves': faculty_total_leaves,
            'all_leave_types': all_leave_types,
        })

    
        # ========== Calculate department totals ==========
    department_totals = {
        'loss_of_pay': 0,
        'total_leaves': 0
    }

    # Initialize totals for each leave type
    for lt in all_leave_types:
        department_totals[lt.code] = 0

    # Calculate totals from faculty_data ONLY if showing data
    if show_data:
        for faculty in faculty_data:
            for lt_item in faculty['leave_counts_list']:
                department_totals[lt_item['code']] += lt_item['count']
            
            department_totals['loss_of_pay'] += faculty['loss_of_pay']
            department_totals['total_leaves'] += faculty['total_leaves']
    
    # Create department_totals_list for template
    department_totals_list = []
    for lt in all_leave_types:
        department_totals_list.append({
            'code': lt.code,
            'count': department_totals.get(lt.code, 0)
        })
    
    # Get all years from leave data
    years_query = LeaveRequest.objects.annotate(
        year=ExtractYear('from_date')
    ).values('year').distinct().order_by('-year')
    
    years = [item['year'] for item in years_query]
    current_year = datetime.now().year
    if current_year not in years:
        years.append(current_year)
    
    months = [
        ('', 'All Months'),
        ('1', 'January'),
        ('2', 'February'),
        ('3', 'March'),
        ('4', 'April'),
        ('5', 'May'),
        ('6', 'June'),
        ('7', 'July'),
        ('8', 'August'),
        ('9', 'September'),
        ('10', 'October'),
        ('11', 'November'),
        ('12', 'December'),
    ]
    
        # ========== Calculate counts for summary cards ==========
    # Get all users in the department (faculty + clerks)
    dept_users = UserDetail.objects.filter(department=user.department).filter(
        Q(role="faculty") | Q(role="clerk")
    )
    
    # Apply gender filter to summary counts if selected
    if selected_genders and not search_used:
        dept_users = dept_users.filter(gender__in=selected_genders)
    
    # Calculate HOD count
    hod_count = dept_users.filter(role__iexact='hod').count()
    
    # Calculate faculty count (including clerks)
    faculty_count = dept_users.filter(
        Q(role__iexact='faculty') | Q(role__iexact='clerk')
    ).count()
    
    # Get all leaves for department members
    dept_leaves = LeaveRequest.objects.filter(user__in=dept_users)
    
    # Apply date filters if provided and showing data
    if show_data and year_filter and year_filter != '':
        try:
            dept_leaves = dept_leaves.filter(from_date__year=int(year_filter))
        except (ValueError, TypeError):
            pass

    if month_list:
        month_nums = []
        for m in month_list:
            try:
                month_num = int(m)
                if 1 <= month_num <= 12:
                    month_nums.append(month_num)
            except (ValueError, TypeError):
                pass
        
        if month_nums:
            leaves = leaves.filter(from_date__month__in=month_nums)
    
        # Count leaves by status for the department
    status_counts = {
        'total': dept_leaves.count(),
        'approved': dept_leaves.filter(current_status__in=['approved', 'auto_approved']).count(),
        'pending': dept_leaves.filter(current_status__in=['applied', 'viewed_by_hod', 'viewed_by_principal', 'forwarded', 'remarks']).count(),
        'rejected': dept_leaves.filter(current_status='rejected').count(),
    }
    
    # Override status counts based on selected filters ONLY if showing data
    if show_data and (show_approved or show_rejected or show_pending):
        # Apply status filters to department leaves
        status_conditions = Q()
        if show_approved:
            status_conditions |= Q(current_status__in=['approved', 'auto_approved'])
        if show_rejected:
            status_conditions |= Q(current_status='rejected')
        if show_pending:
            status_conditions |= Q(current_status__in=['applied', 'viewed_by_hod', 'viewed_by_principal', 'forwarded', 'remarks'])
        
        filtered_dept_leaves = dept_leaves.filter(status_conditions)
        status_counts = {
            'total': filtered_dept_leaves.count(),
            'approved': filtered_dept_leaves.filter(current_status__in=['approved', 'auto_approved']).count(),
            'pending': filtered_dept_leaves.filter(current_status__in=['applied', 'viewed_by_hod', 'viewed_by_principal', 'forwarded', 'remarks']).count(),
            'rejected': filtered_dept_leaves.filter(current_status='rejected').count(),
        }
    
    # Total staff count (HOD + faculty + clerks)
    total_users = hod_count + faculty_count
    
    context = {
        'user': user,
        'faculty_data': faculty_data,
        'years': years,
        'months': months,
        'total_users': total_users,
        'hod_count': hod_count,
        'status_counts': status_counts,
        'total_leaves': total_leaves,
        'female_count': female_count,
        'male_count': male_count,
        'faculty_count': faculty_count,
        'total_lop': total_lop,
        'department_totals': department_totals,
        'department_totals_list': department_totals_list,
        'all_leave_types': all_leave_types,
        'selected_filters': {
            'search': search_filter,
            'year': year_filter,
            'month': month_list,
            'gender_male': gender_male,
            'gender_female': gender_female,
            'approved': show_approved,
            'rejected': show_rejected,
            'pending': show_pending,
        },
        'show_data': show_data,  # Add this flag
        'show_validation_message': show_validation_message,  # Add this flag
    }
    
    return render(request, 'department_reports.html', context)

# Add this new view for modal details
# Add this new view for modal details - ONLY ONE VERSION!

def faculty_leave_details(request, userid):
    """API endpoint to get detailed leave information for a faculty member"""
    try:
        # Check if user is logged in
        logged_in_userid = request.session.get("userid")
        if not logged_in_userid:
            return JsonResponse({'success': False, 'error': 'Not authenticated'}, status=401)
        
        # Get logged in user
        logged_in_user = UserDetail.objects.get(userid=logged_in_userid)
        
        # Check if the requesting user is HOD, Principal, or Superadmin
        if logged_in_user.role.lower() not in ["hod", "principal", "superadmin"]:
            return JsonResponse({'success': False, 'error': 'Only HOD, Principal, or Superadmin can access this data'}, status=403)
        
        # Get the faculty member whose details are requested
        faculty = UserDetail.objects.get(userid=userid)
        
        # For HOD, ensure faculty is in same department
        if logged_in_user.role.lower() == "hod":
            if faculty.department != logged_in_user.department:
                return JsonResponse({'success': False, 'error': 'You can only view faculty from your department'}, status=403)
        
        # ========== NEW: Check source and get appropriate filters ==========
        source = request.GET.get('source', 'college')  # Default to college
        
        # Get ALL filters from request
        show_approved = request.GET.get('approved', 'false') == 'true'
        show_rejected = request.GET.get('rejected', 'false') == 'true'
        show_pending = request.GET.get('pending', 'false') == 'true'
        year_filter = request.GET.get('year', '')
        gender_male = request.GET.get('gender_male', 'false') == 'true'
        gender_female = request.GET.get('gender_female', 'false') == 'true'
        department_filter = request.GET.get('department', '')
        search_filter = request.GET.get('search', '')
        # ========== SUPERADMIN SPECIFIC: Get user_type and multiple departments ==========
        user_type_list = request.GET.getlist('user_type')  # Get multiple user types
        department_ids = request.GET.getlist('department')  # Get multiple departments
        month_list = request.GET.getlist('month')  # Get multiple months
        
        # Build gender filter list
        selected_genders = []
        if gender_male:
            selected_genders.append('Male')
        if gender_female:
            selected_genders.append('Female')
        
        # Get all leaves for this faculty
        leaves = LeaveRequest.objects.filter(user=faculty).order_by('-from_date')

        # ========== APPLY ALL FILTERS FROM REQUEST ==========
        # Only apply filters if they were explicitly provided and we're showing data

        # Apply year filter if provided
        if year_filter and year_filter != '' and year_filter != 'all':
            try:
                leaves = leaves.filter(from_date__year=int(year_filter))
            except (ValueError, TypeError):
                pass

        if month_list:
            month_nums = []
            for m in month_list:
                try:
                    month_num = int(m)
                    if 1 <= month_num <= 12:
                        month_nums.append(month_num)
                except (ValueError, TypeError):
                    pass
            
            if month_nums:
                leaves = leaves.filter(from_date__month__in=month_nums)


        # Apply status filters - CRITICAL FIX HERE
        # Always check ALL status checkboxes, not just source-specific ones
        status_conditions = Q()
        has_status_filter = False

        # Check if ANY status checkbox is selected
        if show_approved or show_rejected or show_pending:
            if show_approved:
                status_conditions |= Q(current_status__in=['approved', 'auto_approved'])
                has_status_filter = True
            
            if show_rejected:
                status_conditions |= Q(current_status='rejected')
                has_status_filter = True
            
            if show_pending:
                status_conditions |= Q(current_status__in=['applied', 'viewed_by_hod', 'viewed_by_principal', 'forwarded', 'remarks'])
                has_status_filter = True
            
            # If any status filter is selected, apply it
            if has_status_filter:
                leaves = leaves.filter(status_conditions)
        # If NO status filters are selected, show ALL statuses (no filter applied)
        else:
            # No status filter selected - show all leaves regardless of status
            pass  # Don't apply any status filter

        # Apply gender filter if ANY gender is selected
        if selected_genders:
            # Note: Gender filter is already applied to the user query, but we don't filter leaves by gender
            pass  # Gender filter is handled at user level, not leave level
        
        # ========== REST OF THE FUNCTION (NO CHANGES NEEDED BELOW) ==========
        # Prepare leave data
        leave_data = []
        for leave in leaves:
            # Determine status
            if leave.current_status in ['approved', 'auto_approved']:
                status = 'Approved'
            elif leave.current_status == 'rejected':
                status = 'Rejected'
            elif leave.current_status in ['applied', 'viewed_by_hod', 'viewed_by_principal', 'forwarded', 'remarks']:
                status = 'Pending'
            else:
                status = leave.current_status.replace('_', ' ').title()
            
            leave_data.append({
                'from_date': leave.from_date.strftime('%d-%m-%Y'),
                'to_date': leave.to_date.strftime('%d-%m-%Y'),
                'no_of_days': leave.no_of_days,
                'leave_type': leave.leave_type,
                'status': status,
                'applied_on': leave.created_at.strftime('%d-%m-%Y'),
                'reason': leave.reason or ''
            })
        
        # Get all active leave types
        all_leave_types = LeaveType.objects.filter(is_active=True).order_by('code')
        
        # Calculate each leave type count based on selected filters
        leave_type_counts = {}
        for lt in all_leave_types:
            # Check gender restrictions
            if lt.gender_specific != 'any':
                if lt.gender_specific == 'female' and faculty.gender != 'Female':
                    leave_type_counts[lt.code] = 0
                    continue
                elif lt.gender_specific == 'male' and faculty.gender != 'Male':
                    leave_type_counts[lt.code] = 0
                    continue
            
            # Count based on filtered leaves (already has date and status filters applied)
            count = leaves.filter(leave_type=lt.code).aggregate(
                total=Sum('no_of_days')
            )['total'] or 0
            
            leave_type_counts[lt.code] = count

        # Calculate total leaves
        total_leaves = sum(leave_type_counts.values())
        
        # Loss of Pay calculation - CORRECTED VERSION
        loss_of_pay = 0
        
        # LOP should only come from rejected leaves that were taken as LOP
        # Filter from the already filtered leaves query
        lop_leaves = leaves.filter(
            current_status='rejected',  # CRITICAL: Only rejected leaves
            rejection_action='take_leave',
            rejection_action_taken=True
        )
        loss_of_pay = lop_leaves.aggregate(total=Sum('no_of_days'))['total'] or 0
        
        # Create faculty info
        faculty_info = {
            'name': faculty.name,
            'userid': faculty.userid,
            'gender': faculty.gender,
            'department': str(faculty.department) if faculty.department else 'N/A',
            'role': faculty.role,
            'loss_of_pay': loss_of_pay,
            'total_leaves': total_leaves,
            'leave_type_counts': leave_type_counts,
        }
        
        # Return JSON response WITH filters and source
        return JsonResponse({
            'success': True,
            'faculty': faculty_info,
            'leaves': leave_data,
            'filters': {
                'source': source,
                'approved': show_approved,
                'rejected': show_rejected,
                'pending': show_pending,
                'year': year_filter,
                'month': month_list,
                'gender_male': gender_male,
                'gender_female': gender_female,
                'department': department_filter,
                'search': search_filter
            }
        })
        
    except UserDetail.DoesNotExist as e:
        return JsonResponse({'success': False, 'error': f'User not found: {str(e)}'}, status=404)
    except Exception as e:
        return JsonResponse({'success': False, 'error': f'Server error: {str(e)}'}, status=500)
def college_reports(request):
    """College Reports for Principal - View all leaves including HOD leaves"""
    # Check if user is logged in and is principal
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in to view college reports.")
        return redirect("login")
    
    try:
        user = UserDetail.objects.get(userid=userid)
        user_role = (user.role or "").strip().lower()
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("login")
    
    # Only principal can access college reports
    if user_role != "principal":
        messages.error(request, "You are not authorized to view college reports.")
        return redirect("dashboard")
    
    departments = Department.objects.all().order_by('name')

    # ========== NEW: MULTI-SELECT FILTERS (LIKE SUPERADMIN) ==========
    # Get MULTIPLE departments (not single)
    department_ids = request.GET.getlist('department')
    
    # Gender checkboxes
    gender_male = request.GET.get('gender_male', 'false') == 'true'
    gender_female = request.GET.get('gender_female', 'false') == 'true'
    
    # Build gender filter list
    selected_genders = []
    if gender_male:
        selected_genders.append('Male')
    if gender_female:
        selected_genders.append('Female')
    
    # Year and month filters
    year_filter = request.GET.get('year', '')
    month_list = request.GET.getlist('month')  # MULTIPLE months
    
    # Status checkboxes
    show_approved = request.GET.get('approved', 'false') == 'true'
    show_rejected = request.GET.get('rejected', 'false') == 'true'
    show_pending = request.GET.get('pending', 'false') == 'true'
    
    # Search filter
    search_filter = request.GET.get('search', '')
    
    # Get all users for department-wise counting
    all_users_for_dept_count = UserDetail.objects.filter(
        Q(role="faculty") | Q(role="hod") | Q(role="clerk")
    )

    # Apply MULTI-SELECT department filter
    if department_ids:
        try:
            dept_ids = [int(dept_id) for dept_id in department_ids if dept_id]
            if dept_ids:
                all_users_for_dept_count = all_users_for_dept_count.filter(department_id__in=dept_ids)
        except (ValueError, TypeError):
            all_users_for_dept_count = all_users_for_dept_count.filter(department__name__icontains=department_ids)

    if selected_genders:
        all_users_for_dept_count = all_users_for_dept_count.filter(gender__in=selected_genders)

    # Prepare department data with counts
    dept_data = []
    for dept in departments:
        dept_users = all_users_for_dept_count.filter(department=dept)
        dept_male = dept_users.filter(gender='Male').count()
        dept_female = dept_users.filter(gender='Female').count()
        
        dept_data.append({
            'id': dept.id,
            'name': dept.name,
            'male_count': dept_male,
            'female_count': dept_female,
            'total': dept_male + dept_female
        })

    # ========== FILTER VALIDATION LOGIC ==========
    show_data = False
    show_validation_message = False
    filter_warning = None

    # Check if search is used (search works independently)
    search_used = bool(search_filter)

    # Check if department filter is used
    dept_used = bool(department_ids)

    # Check if any status is selected
    status_selected = show_approved or show_rejected or show_pending

    # Check if any gender is selected
    gender_selected = bool(selected_genders)

    # Check if year or month is selected
    date_selected = bool(year_filter) or bool(month_list)

    # Determine if we should show data
    if search_used or dept_used:
        # Search and department work independently - show all data
        show_data = True
        show_validation_message = False
    elif date_selected:
        # If date is selected (year OR month), require status AND gender
        if status_selected and gender_selected:
            show_data = True
            show_validation_message = False
        else:
            show_data = False
            if not status_selected and not gender_selected:
                filter_warning = "When using date filters, please select at least one Gender (Male/Female) and one Leave Status (Approved/Rejected/Pending)"
            elif not status_selected:
                filter_warning = "When using date filters, please select at least one Leave Status (Approved, Rejected, or Pending)"
            elif not gender_selected:
                filter_warning = "When using date filters, please select at least one Gender (Male or Female)"
    else:
        # No filters selected - show empty state with message
        show_data = False
        show_validation_message = True
        if not search_used and not dept_used and not date_selected:
            filter_warning = "Please select filters to view data. You can use Search, Department, or select Year/Month with Gender and Status."
    
    # Get all users (faculty, HODs, and clerks) for college-wide view
    users_list = UserDetail.objects.filter(
        Q(role="faculty") | Q(role="hod") | Q(role="clerk")
    )
    
    # Apply search filter if provided
    if search_filter:
        users_list = users_list.filter(
            Q(name__icontains=search_filter) | 
            Q(userid__icontains=search_filter)
        )
    
    # Apply MULTI-SELECT department filter
    if department_ids:
        try:
            dept_ids = [int(dept_id) for dept_id in department_ids if dept_id]
            if dept_ids:
                users_list = users_list.filter(department_id__in=dept_ids)
        except (ValueError, TypeError):
            # If not integers, filter by name (fallback)
            users_list = users_list.filter(department__name__icontains=','.join(department_ids))
    
    # Apply gender filter if any gender is selected AND we should show data
    # Apply gender filter if any gender is selected
    if selected_genders:
        users_list = users_list.filter(gender__in=selected_genders)
    
    # Get all unique departments
    departments = Department.objects.all().order_by('name')
    
    # Count roles
    faculty_count = users_list.filter(Q(role="faculty") | Q(role="clerk")).count()
    hod_count = users_list.filter(role="hod").count()
    
    # Get all years from leave data
    years_query = LeaveRequest.objects.annotate(
        year=ExtractYear('from_date')
    ).values('year').distinct().order_by('-year')
    
    years = [item['year'] for item in years_query]
    current_year = datetime.now().year
    if current_year not in years:
        years.append(current_year)
    
    # Months for dropdown (as checkboxes)
    months = [
        ('1', 'January'),
        ('2', 'February'),
        ('3', 'March'),
        ('4', 'April'),
        ('5', 'May'),
        ('6', 'June'),
        ('7', 'July'),
        ('8', 'August'),
        ('9', 'September'),
        ('10', 'October'),
        ('11', 'November'),
        ('12', 'December'),
    ]
    
    # Get all active leave types from database
    all_leave_types = LeaveType.objects.filter(is_active=True).order_by('code')
    
    # Convert leave types to JSON for JavaScript
    all_leave_types_json = json.dumps([
        {
            'code': lt.code,
            'name': lt.name,
            'gender_specific': lt.gender_specific
        }
        for lt in all_leave_types
    ], cls=DjangoJSONEncoder)
    
    combined_data = []
    female_count = 0
    male_count = 0

    # Process each person
    for person in users_list:
        # Base query for this person's leaves
        leaves_query = Q(user=person)
        
        # Apply date filters if provided and showing data
        if show_data and year_filter:
            leaves_query &= Q(from_date__year=year_filter)
        
        if show_data and month_list:
            # MULTIPLE MONTHS FILTER
            month_nums = []
            for m in month_list:
                try:
                    month_num = int(m)
                    if 1 <= month_num <= 12:
                        month_nums.append(month_num)
                except (ValueError, TypeError):
                    pass
            
            if month_nums:
                leaves_query &= Q(from_date__month__in=month_nums)
        
        # Apply status filter if any status is selected
        if show_data and (show_approved or show_rejected or show_pending):
            status_conditions = Q()
            if show_approved:
                status_conditions |= Q(current_status__in=['approved', 'auto_approved'])
            if show_rejected:
                status_conditions |= Q(current_status='rejected')
            if show_pending:
                status_conditions |= Q(current_status__in=['applied', 'viewed_by_hod', 
                                                        'viewed_by_principal', 'forwarded', 
                                                        'remarks'])
            leaves_query &= status_conditions
        
        # Get filtered leaves for this person (only if showing data)
        filtered_leaves = LeaveRequest.objects.filter(leaves_query) if show_data else LeaveRequest.objects.none()
        
        # Calculate leave counts based on ALL filtered leaves
        leave_counts_list = []
        total_leaves = 0
        
        if show_data:
            # Get ALL filtered leaves (not just approved)
            all_filtered_leaves = filtered_leaves
            
            for lt in all_leave_types:
                # Check gender restrictions
                if lt.gender_specific != 'any':
                    if lt.gender_specific == 'female' and person.gender != 'Female':
                        count = 0
                    elif lt.gender_specific == 'male' and person.gender != 'Male':
                        count = 0
                    else:
                        # Count from ALL filtered leaves
                        count = all_filtered_leaves.filter(leave_type=lt.code).aggregate(
                            total=Sum('no_of_days')
                        )['total'] or 0
                else:
                    # Count from ALL filtered leaves
                    count = all_filtered_leaves.filter(leave_type=lt.code).aggregate(
                        total=Sum('no_of_days')
                    )['total'] or 0
                
                leave_counts_list.append({
                    'code': lt.code,
                    'name': lt.name,
                    'count': count
                })
                total_leaves += count
        else:
            # Not showing data - initialize with zeros
            for lt in all_leave_types:
                leave_counts_list.append({
                    'code': lt.code,
                    'name': lt.name,
                    'count': 0
                })
        
        # Loss of Pay calculation - RESPECT DATE FILTERS
        loss_of_pay = 0
        if show_data:
            # Start with LOP query
            lop_query = LeaveRequest.objects.filter(
                user=person,
                rejection_action='take_leave',
                rejection_action_taken=True,
                current_status='rejected'  # Add this to ensure only rejected leaves
            )
            
            # Apply date filters if provided
            if year_filter and year_filter != '':
                try:
                    lop_query = lop_query.filter(from_date__year=int(year_filter))
                except (ValueError, TypeError):
                    pass
            
            if month_list:
                month_nums = []
                for m in month_list:
                    try:
                        month_num = int(m)
                        if 1 <= month_num <= 12:
                            month_nums.append(month_num)
                    except (ValueError, TypeError):
                        pass
                
                if month_nums:
                    lop_query = lop_query.filter(from_date__month__in=month_nums)
            
            # Apply status filter if showing rejected leaves
            if show_rejected:
                loss_of_pay = lop_query.aggregate(total=Sum('no_of_days'))['total'] or 0
            elif not (show_approved or show_pending):
                # If no status filter selected, show all LOP
                loss_of_pay = lop_query.aggregate(total=Sum('no_of_days'))['total'] or 0
        
        # Count genders
        if person.gender == 'Female':
            female_count += 1
        elif person.gender == 'Male':
            male_count += 1
        
        person_data = {
            'name': person.name,
            'userid': person.userid,
            'gender': person.gender,
            'department': person.department.name if person.department else 'N/A',
            'role': person.role,
            'leave_counts_list': leave_counts_list,
            'loss_of_pay': loss_of_pay,
            'total_leaves': total_leaves,
        }
        
        combined_data.append(person_data)
    
    # Calculate department totals (only if showing data)
    department_totals = {
        'loss_of_pay': 0,
        'total_leaves': 0
    }

    # Initialize totals for each leave type dynamically
    for lt in all_leave_types:
        department_totals[lt.code] = 0

    # Calculate totals only if showing data
    if show_data:
        for person in combined_data:
            for lt_item in person['leave_counts_list']:
                leave_code = lt_item['code']
                count = lt_item['count']
                if leave_code in department_totals:
                    department_totals[leave_code] += count
            
            department_totals['loss_of_pay'] += person['loss_of_pay']
            department_totals['total_leaves'] += person['total_leaves']
    else:
        # Initialize with zeros when not showing data
        for lt in all_leave_types:
            department_totals[lt.code] = 0
        department_totals['loss_of_pay'] = 0
        department_totals['total_leaves'] = 0
    
    # Calculate status counts for summary cards
    all_leaves_query = LeaveRequest.objects.all()

    if show_data:
        # Apply MULTI-SELECT department filter
        if department_ids:
            try:
                dept_ids = [int(dept_id) for dept_id in department_ids if dept_id]
                if dept_ids:
                    all_leaves_query = all_leaves_query.filter(user__department_id__in=dept_ids)
            except (ValueError, TypeError):
                pass
        
        if year_filter:
            all_leaves_query = all_leaves_query.filter(from_date__year=year_filter)
        
        if month_list:
            month_nums = []
            for m in month_list:
                try:
                    month_num = int(m)
                    if 1 <= month_num <= 12:
                        month_nums.append(month_num)
                except (ValueError, TypeError):
                    pass
            
            if month_nums:
                all_leaves_query = all_leaves_query.filter(from_date__month__in=month_nums)
        
        # Apply gender filter to leaves
        if selected_genders:
            all_leaves_query = all_leaves_query.filter(user__gender__in=selected_genders)
        
        # Apply status filters to leaves
        if show_approved or show_rejected or show_pending:
            status_conditions = Q()
            if show_approved:
                status_conditions |= Q(current_status__in=['approved', 'auto_approved'])
            if show_rejected:
                status_conditions |= Q(current_status='rejected')
            if show_pending:
                status_conditions |= Q(current_status__in=['applied', 'viewed_by_hod', 
                                                          'viewed_by_principal', 'forwarded', 
                                                          'remarks'])
            all_leaves_query = all_leaves_query.filter(status_conditions)
    
    status_counts = {
        'total': all_leaves_query.count() if show_data else 0,
        'approved': all_leaves_query.filter(current_status__in=['approved', 'auto_approved']).count() if show_data else 0,
        'pending': all_leaves_query.filter(current_status__in=['applied', 'viewed_by_hod', 
                                                               'viewed_by_principal', 'forwarded', 
                                                               'remarks']).count() if show_data else 0,
        'rejected': all_leaves_query.filter(current_status='rejected').count() if show_data else 0,
    }
    
    # Calculate total LOP
    total_lop = sum(p['loss_of_pay'] for p in combined_data) if show_data else 0
    
    # Calculate total users
    total_users = len(combined_data)
    
    # Add filter warning if any
    if filter_warning:
        messages.warning(request, filter_warning)
    
    context = {
        'user': user,
        'departments': departments,
        'years': years,
        'months': months,
        'faculty_data': combined_data,
        'status_counts': status_counts,
        'department_totals': department_totals,
        'dept_data': dept_data,
        'faculty_count': faculty_count,
        'hod_count': hod_count,
        'female_count': female_count,
        'male_count': male_count,
        'total_lop': total_lop,
        'total_users': total_users,
        'all_leave_types': all_leave_types,
        'all_leave_types_json': all_leave_types_json,
        'selected_filters': {
            'department_ids': department_ids,  # Changed from 'department'
            'gender_male': gender_male,
            'gender_female': gender_female,
            'year': year_filter,
            'month_list': month_list,  # Changed from 'month'
            'approved': show_approved,
            'rejected': show_rejected,
            'pending': show_pending,
            'search': search_filter,
        },
        'show_data': show_data,
        'show_validation_message': show_validation_message,
    }
    
    return render(request, 'college_reports.html', context)



def view_leave_details(request, leave_id):
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in.")
        return redirect("login")

    try:
        user = UserDetail.objects.get(userid=userid)
        leave = get_object_or_404(LeaveRequest, id=leave_id)
    except (UserDetail.DoesNotExist, LeaveRequest.DoesNotExist):
        messages.error(request, "Leave not found.")
        return redirect("dashboard")

    user_role = (user.role or "").strip().lower()
     # ✅ ADD SUPERADMIN PERMISSION HERE
    if user_role == "superadmin":
        # Superadmin can view principal's leaves
        if leave.user.role.lower() != "principal":
            messages.error(request, "Superadmin can only view principal's leaves.")
            return redirect("dashboard")
        
        # Mark as viewed by superadmin
        if not leave.superadmin_viewed:
            leave.superadmin_viewed = True
            leave.superadmin_viewed_at = timezone.now()
            leave.superadmin_viewed_faculty_leave = True
            leave.superadmin_viewed_faculty_leave_at = timezone.now()
            leave.current_status = 'viewed_by_superadmin'
            leave.save()
    # Mark as viewed based on role
    elif user_role == "hod":
        if leave.user.department != user.department:
            messages.error(request, "You can only view leaves from your department.")
            return redirect("departmental_approvals")
        
         # Mark as viewed by HOD and update status
        if not leave.hod_viewed:
            leave.hod_viewed = True
            leave.hod_viewed_at = timezone.now()
            leave.hod_viewed_faculty_leave = True
            leave.hod_viewed_faculty_leave_at = timezone.now()
            
            # Update status if currently 'applied'
            if leave.current_status == 'applied':
                leave.current_status = 'viewed_by_hod'
            
            leave.save()
        
    elif user_role == "principal":
        # Mark as viewed by Principal - ONLY if not already viewed
        # Principal viewing doesn't change status
        if not leave.principal_viewed:
            leave.principal_viewed = True
            leave.principal_viewed_at = timezone.now()
            
            leave.save(update_fields=["principal_viewed", "principal_viewed_at"])
       
    else:
        messages.error(request, "You are not authorized to view this page.")
        return redirect("dashboard")

    # Get documents for this leave
    documents = leave.documents.all()
    
    return render(request, 'view_leave_details.html', {
        'user': user,
        'leave': leave,
        'class_arrangements': [],
        'show_class_arrangements': False,
        'documents': documents
    })
# Add this function to your views.py file (anywhere after your existing views)
def view_leave_documents(request, leave_id):
    # Check if user is logged in
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in.")
        return redirect("login")
    
    # Get the user
    try:
        user = UserDetail.objects.get(userid=userid)
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("login")
    
    # Get the leave request
    leave_request = get_object_or_404(LeaveRequest, id=leave_id)
    
    # Check if user has permission to view these documents
    can_view = False
    
    if leave_request.user == user:
        can_view = True  # Applicant can view their own documents
    elif user.role.upper() == "HOD" and leave_request.hod == user:
        can_view = True  # HOD can view documents of leaves from their department
    elif user.role.upper() == "PRINCIPAL":
        can_view = True  # Principal can view all documents
    elif user.role.upper() == "CLERK":
        can_view = True  # Clerk can view all documents
    
    if not can_view:
        messages.error(request, "You don't have permission to view these documents.")
        return redirect("dashboard")
    
    # Get all documents for this leave
    documents = leave_request.documents.all()
    
    return render(request, "view_documents.html", {
        "leave_request": leave_request,
        "documents": documents,
        "user": user
    })
def departmental_approvals_view(request):
    """Separate page for HOD/Principal to view pending approvals"""
    # 1) Check login
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in.")
        return redirect("login")

    # 2) Fetch user and check role
    try:
        user = UserDetail.objects.get(userid=userid)
        user_role = (user.role or "").strip().lower()
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("login")
    
    current_date = timezone.now().date()
    # ✅ MOVE one_day_ago HERE so it's available for all roles
    one_day_ago = timezone.now() - timedelta(hours=24)
    pending_requests = []
    total_pending = 0
    if user_role == "hod":
        one_day_ago = timezone.now() - timedelta(hours=24)
        # ALL leaves until date (stays visible)
        all_leaves = LeaveRequest.objects.filter(
            user__department=user.department,
            ).filter(
            Q(to_date__gte=current_date) |  # ✅ Keep this for regular leaves
            Q(
                Q(leave_type='EL') & 
                Q(created_at__gte=one_day_ago)  # ✅ ADD TIME LIMIT
            )
        ).exclude(user=user).select_related('user').order_by("-created_at")
        
        # Leaves needing HOD action (count decreases)
        pending_action_leaves = LeaveRequest.objects.filter(
            user__department=user.department,
            hod_action_taken=False,
            principal_action_taken=False,
            ).filter(
            Q(to_date__gte=current_date) |  # ✅ Keep this for regular leaves
            Q(
                Q(leave_type='EL') & 
                Q(created_at__gte=one_day_ago)  # ✅ ADD TIME LIMIT
            )
        ).exclude(user=user)
        
        total_pending = pending_action_leaves.count()
        pending_requests = all_leaves  # Show ALL leaves in table
        
    elif user_role == "principal":
        one_day_ago = timezone.now() - timedelta(hours=24)
        
        # Principal should NOT see their own leaves
        # They should only see leaves from HODs and Faculty
        all_leaves = LeaveRequest.objects.filter(
            Q(forwarded_to_principal=True) | Q(user__role='hod'),
            user__role__in=['faculty', 'hod'],  # EXCLUDE principal's own leaves
        ).filter(
            Q(to_date__gte=current_date) |
            Q(
                Q(leave_type='EL') & 
                Q(created_at__gte=one_day_ago)
            )
        ).exclude(user=user).select_related('user', 'hod').order_by("-created_at")
        
        # Leaves needing Principal action (only faculty/HOD leaves)
        pending_action_leaves = all_leaves.filter(
            principal_action_taken=False,
        )
        
        total_pending = pending_action_leaves.count()
        pending_requests = all_leaves
     # ADD THIS NEW SECTION FOR SUPERADMIN
    elif user_role == "superadmin":
        print(f"DEBUG: Superadmin accessing approvals - User: {user.name}")
        
        current_date = timezone.now().date()
        one_day_ago = timezone.now() - timedelta(hours=24)
        
        # ✅ Get ALL principal leaves that need superadmin action
        all_leaves = LeaveRequest.objects.filter(
            user__role='principal',  # ✅ Only principal's leaves
        ).filter(
            Q(to_date__gte=current_date) |  # ✅ Regular leaves
            Q(
                Q(leave_type='EL') & 
                Q(created_at__gte=one_day_ago)  # ✅ Emergency leaves time limit
            )
        ).select_related('user', 'superadmin').order_by("-created_at")
        
        # ✅ Count only pending ones that superadmin can act on
        pending_action_leaves = all_leaves.filter(
            superadmin_approved='pending',  # ✅ Must be pending
            superadmin_action_taken=False,  # ✅ Superadmin hasn't acted
            current_status__in=['applied', 'viewed_by_superadmin', 'forwarded']  # ✅ Appropriate statuses
        )
        
        total_pending = pending_action_leaves.count()
        pending_requests = all_leaves  # Show ALL leaves
        
        print(f"DEBUG: {total_pending} leaves pending out of {all_leaves.count()} total leaves")
        
        # Debug each leave
        for leave in pending_requests:
            print(f"DEBUG Leave {leave.id}:")
            print(f"  - User: {leave.user.name} ({leave.user.role})")
            print(f"  - Superadmin Approved: {leave.superadmin_approved}")
            print(f"  - Superadmin Action Taken: {leave.superadmin_action_taken}")
            print(f"  - Current Status: {leave.current_status}")
            print(f"  - From Date: {leave.from_date}")
        
        print(f"DEBUG: {total_pending} leaves pending superadmin action")
    else:
        messages.error(request, "You are not authorized.")
        return redirect("dashboard")

    context = {
        "user": user,
        "pending_requests": pending_requests,
        "total_pending": total_pending,
        "current_datetime": timezone.now(),
        "current_date": current_date,
        "user_role": user_role,
    }
    
    return render(request, "departmental_approvals.html", context)


def mark_as_viewed(request, leave_id):
    """Mark a leave as viewed by HOD or Principal"""
    userid = request.session.get("userid")
    if not userid:
        return JsonResponse({'status': 'error', 'message': 'Not logged in'}, status=401)
    
    try:
        user = UserDetail.objects.get(userid=userid)
        leave = LeaveRequest.objects.get(id=leave_id)
    except (UserDetail.DoesNotExist, LeaveRequest.DoesNotExist):
        return JsonResponse({'status': 'error', 'message': 'Not found'}, status=404)
    
    user_role = (user.role or "").strip().lower()
    
    if user_role == "hod":
        leave.hod_viewed_faculty_leave = True
        leave.hod_viewed_faculty_leave_at = timezone.now()
        leave.current_status = 'viewed_by_hod'
        leave.save()
    elif user_role == "principal":
        leave.principal_viewed_faculty_leave = True
        leave.principal_viewed_faculty_leave_at = timezone.now()
        leave.current_status = 'viewed_by_principal'
        leave.save()
    
    return JsonResponse({'status': 'success', 'message': 'Marked as viewed'})

 # Add this for testing, remove in production if you have CSRF properly set

def upload_profile_picture(request):
    print("=" * 50)
    print("=== UPLOAD PROFILE PICTURE FUNCTION CALLED ===")
    print(f"Method: {request.method}")
    print(f"User in session: {request.session.get('userid')}")
    
    if request.method != 'POST':
        print("Not a POST request, redirecting to dashboard")
        return redirect('dashboard')
    
    # Check if user is logged in
    userid = request.session.get("userid")
    if not userid:
        print("ERROR: No user ID in session. User not logged in.")
        print(f"Session keys: {list(request.session.keys())}")
        messages.error(request, "Please login first")
        return redirect('login')  # This should work since you have name='login'
    
    print(f"User ID from session: {userid}")
    
    try:
        user = UserDetail.objects.get(userid=userid)
        print(f"Found user: {user.name}")
    except UserDetail.DoesNotExist:
        print(f"ERROR: User with ID {userid} not found in database")
        messages.error(request, "User not found")
        return redirect('dashboard')
    
    # Check if file was uploaded
    if 'profile_picture' not in request.FILES:
        print("ERROR: No 'profile_picture' in request.FILES")
        print(f"Available FILES: {list(request.FILES.keys())}")
        messages.error(request, "No file selected")
        return redirect('dashboard')
    
    file = request.FILES['profile_picture']
    print(f"File received: {file.name}")
    print(f"File size: {file.size} bytes")
    print(f"Content type: {file.content_type}")
    
    try:
        print("Attempting to save file...")
        
        # Save the file
        user.profile_picture = file
        user.save()
        
        print("SUCCESS: File saved!")
        print(f"Profile picture path: {user.profile_picture}")
        messages.success(request, "Profile picture updated successfully!")
        
    except Exception as e:
        print(f"ERROR saving file: {str(e)}")
        import traceback
        traceback.print_exc()  # Print full error traceback
        messages.error(request, f"Error saving file: {str(e)}")
    
    print("=" * 50)
    return redirect('dashboard')

def verify_delete_user(request, user_id):
    """Verify OTP before deleting user"""
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in.")
        return redirect("login")
    
    try:
        superadmin_user = UserDetail.objects.get(userid=userid)
        if superadmin_user.role.lower() != "superadmin":
            messages.error(request, "Only superadmin can access this page.")
            return redirect("dashboard")
        
        user_to_delete = UserDetail.objects.get(id=user_id)
        
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("delete_user")
    
    # Check if OTP is still valid (10 minutes)
    otp_time_str = request.session.get('delete_otp_time')
    if otp_time_str:
        try:
            # Fix: Use datetime.fromisoformat instead of timezone.datetime.fromisoformat
            otp_time = datetime.fromisoformat(otp_time_str.replace('Z', '+00:00'))
            # Make otp_time timezone aware
            otp_time = timezone.make_aware(otp_time)
            
            if timezone.now() - otp_time > timezone.timedelta(minutes=10):
                messages.error(request, "OTP has expired. Please request a new one.")
                return redirect("delete_user")
        except (ValueError, AttributeError) as e:
            # If parsing fails, redirect to delete page
            messages.error(request, "OTP session expired. Please request a new one.")
            return redirect("delete_user")
    
    if request.method == "POST":
        entered_otp = request.POST.get("otp", "").strip()
        stored_otp = request.session.get('delete_otp')
        stored_user_id = request.session.get('delete_user_id')
        
        if not stored_otp or not stored_user_id:
            messages.error(request, "No OTP found. Please request a new one.")
            return redirect("delete_user")
        
        if stored_user_id != user_to_delete.userid:
            messages.error(request, "User mismatch. Please start over.")
            return redirect("delete_user")
        
        if entered_otp == stored_otp:
            # OTP verified, proceed with deletion
            # Send notification to user being deleted
            subject = "Account Deletion Notification"
            message = f"""
            Dear {user_to_delete.name},
            
            Your account with User ID: {user_to_delete.userid} has been deleted from the College Leave Management System.
            
            Account Details:
            - Name: {user_to_delete.name}
            - Department: {user_to_delete.department}
            - Role: {user_to_delete.role}
            
            This action was performed by: {superadmin_user.name} ({superadmin_user.userid})
            
            If you believe this is a mistake, please contact the administration immediately.
            
            Regards,
            College Leave Management System
            """
            
            try:
                # Send notification to user being deleted
                send_mail(
                    subject,
                    message,
                    settings.DEFAULT_FROM_EMAIL,
                    [user_to_delete.email],
                    fail_silently=False,
                )
                
                # Also send confirmation to clerk
                send_mail(
                    "User Deletion Confirmation",
                    f"User {user_to_delete.name} ({user_to_delete.userid}) has been successfully deleted.",
                    settings.DEFAULT_FROM_EMAIL,
                    [superadmin_user.email],
                    fail_silently=False,
                )
                
                # Delete the user
                user_to_delete.delete()
                
                # Clear OTP session
                request.session.pop('delete_otp', None)
                request.session.pop('delete_user_id', None)
                request.session.pop('delete_otp_time', None)
                
                messages.success(request, f"User {user_to_delete.name} ({user_to_delete.userid}) has been deleted successfully. Notifications have been sent.")
                return redirect("dashboard")
                
            except Exception as e:
                messages.error(request, f"Error deleting user: {str(e)}")
                return redirect("delete_user")
        else:
            messages.error(request, "Invalid OTP. Please try again.")
    
    return render(request, "verify_delete.html", {
        "user": superadmin_user,
        "user_to_delete": user_to_delete,
    })

# ALTERNATIVE: If you prefer email verification link instead of OTP
def confirm_delete_user(request, user_id, token):
    """Alternative: Email verification link method (optional)"""
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in.")
        return redirect("login")
    
    try:
        superadmin_user = UserDetail.objects.get(userid=userid)
        if superadmin_user.role.lower() != "superadmin":
            messages.error(request, "Only superadmin can access this page.")
            return redirect("dashboard")
        
        user_to_delete = UserDetail.objects.get(id=user_id)
        
        # Verify token (simple implementation)
        expected_token = secrets.token_urlsafe(32)
        # In reality, you'd generate and store this token properly
        
        if token == expected_token:
            # Delete the user
            user_name = user_to_delete.name
            user_userid = user_to_delete.userid
            user_to_delete.delete()
            
            messages.success(request, f"User {user_name} ({user_userid}) has been deleted successfully.")
        else:
            messages.error(request, "Invalid verification link.")
            
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found.")
    
    return redirect("dashboard")

def view_deletion_logs(request):
    """View all user deletion logs (for admin/clerk)"""
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in.")
        return redirect("login")
    
    try:
        user = UserDetail.objects.get(userid=userid)
        if user.role.lower() not in ["superadmin", "principal"]:
            messages.error(request, "You are not authorized to view deletion logs.")
            return redirect("dashboard")
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("login")
    
    logs = UserDeletionLog.objects.all().order_by('-deletion_time')
    
    return render(request, "deletion_logs.html", {
        "user": user,
        "logs": logs
    })


# After all imports and before change_password function

def delete_user_view(request):
    """Clerk can search for a user and initiate deletion with OTP verification"""
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in.")
        return redirect("login")
    
    try:
        superadmin_user = UserDetail.objects.get(userid=userid)  # Changed variable name
        if superadmin_user.role.lower() != "superadmin":  # Changed from "clerk" to "superadmin"
            messages.error(request, "Only superadmins can access this page.")  # Updated message
            return redirect("dashboard")
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("login")
    
    user_to_delete = None
    otp_sent = False
    otp_error = None
    
    if request.method == "POST" and 'search_user' in request.POST:
        search_userid = request.POST.get("search_userid", "").strip()
        if search_userid:
            try:
                user_to_delete = UserDetail.objects.get(userid=search_userid)
                if user_to_delete.userid == superadmin_user.userid:
                    messages.error(request, "You cannot delete your own account.")
                    user_to_delete = None
            except UserDetail.DoesNotExist:
                messages.error(request, f"User with ID '{search_userid}' not found.")
    
    elif request.method == "POST" and 'send_otp' in request.POST:
        target_userid = request.POST.get("target_userid")
        try:
            user_to_delete = UserDetail.objects.get(userid=target_userid)
            
            # Generate OTP (6 digits)
            otp = str(random.randint(100000, 999999))
            
            # Store OTP in session (valid for 10 minutes)
            request.session['delete_otp'] = otp
            request.session['delete_user_id'] = user_to_delete.userid
            request.session['delete_otp_time'] = timezone.now().timestamp()  # Store as timestamp
            
            # Send OTP to USER'S email (the user being deleted)
            subject = "OTP Verification for Account Deletion"
            message = f"""
            Dear {user_to_delete.name},
            
            A request has been made to delete your account from the College Leave Management System.
            
            Your OTP for verification is: {otp}
            
            This OTP is valid for 10 minutes.
            
            Account Details:
            - Name: {user_to_delete.name}
            - User ID: {user_to_delete.userid}
            - Role: {user_to_delete.role}
            - Department: {user_to_delete.department}
            
            Requested by: {superadmin_user.name} ({superadmin_user.userid})
            
            If you did not request this account deletion, please:
            1. Do NOT share this OTP with anyone
            2. Contact the administration immediately
            3. Change your password if you suspect unauthorized access
            
            Regards,
            College Leave Management System
            """
            
            try:
                # SEND OTP TO USER'S EMAIL (not clerk's email)
                send_mail(
                    subject,
                    message,
                    settings.DEFAULT_FROM_EMAIL,
                    [user_to_delete.email],  # Changed to user's email
                    fail_silently=False,
                )
                otp_sent = True
                messages.success(request, f"OTP has been sent to {user_to_delete.name}'s email ({user_to_delete.email}).")
                
            except Exception as e:
                otp_error = f"Failed to send OTP email: {str(e)}"
                messages.error(request, otp_error)
            
        except UserDetail.DoesNotExist:
            messages.error(request, "User not found.")
    
    elif request.method == "POST" and 'verify_otp' in request.POST:
        # Handle OTP verification and deletion
        return verify_and_delete_user(request)
    
    return render(request, "delete_user.html", {
        "user": superadmin_user,
        "user_to_delete": user_to_delete,
        "otp_sent": otp_sent,
        "otp_error": otp_error,
    })

def verify_and_delete_user(request):
    """Verify OTP and delete user from the same page"""
    userid = request.session.get("userid")
    if not userid:
        messages.error(request, "You must be logged in.")
        return redirect("login")
    
    try:
        superadmin_user = UserDetail.objects.get(userid=userid)
        if superadmin_user.role.lower() != "superadmin":
            messages.error(request, "Only superadmin can access this page.")
            return redirect("dashboard")
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("login")
    
    entered_otp = request.POST.get("otp", "").strip()
    stored_otp = request.session.get('delete_otp')
    stored_user_id = request.session.get('delete_user_id')
    otp_timestamp = request.session.get('delete_otp_time')
    
    if not stored_otp or not stored_user_id or not otp_timestamp:
        messages.error(request, "No OTP found. Please request a new one.")
        return redirect("delete_user")
    
    # Check if OTP is still valid (10 minutes)
    # FIX: Use datetime.fromtimestamp with timezone.utc
    try:
        otp_time = datetime.fromtimestamp(otp_timestamp, tz=pytz.UTC)  # Changed this line
        if timezone.now() - otp_time > timedelta(minutes=10):  # Added timedelta
            messages.error(request, "OTP has expired. Please request a new one.")
            # Clear expired OTP
            request.session.pop('delete_otp', None)
            request.session.pop('delete_user_id', None)
            request.session.pop('delete_otp_time', None)
            return redirect("delete_user")
    except Exception as e:
        messages.error(request, f"Error deleting user: {str(e)}")
        return redirect("delete_user")
    
    if entered_otp != stored_otp:
        messages.error(request, "Invalid OTP. Please try again.")
        # Keep showing the same user
        try:
            user_to_delete = UserDetail.objects.get(userid=stored_user_id)
            return render(request, "delete_user.html", {
                "user": superadmin_user,
                "user_to_delete": user_to_delete,
                "otp_sent": True,
                "otp_error": "Invalid OTP. Please try again.",
            })
        except UserDetail.DoesNotExist:
            messages.error(request, "User not found.")
            return redirect("delete_user")
    
    # OTP verified, proceed with deletion
    try:
        user_to_delete = UserDetail.objects.get(userid=stored_user_id)
        
        # Store user details before deletion
        deleted_user_name = user_to_delete.name
        deleted_user_id = user_to_delete.userid
        deleted_user_email = user_to_delete.email
        deleted_user_department = user_to_delete.department
        deleted_user_role = user_to_delete.role
        
        # Send final deletion notification to user
        subject = "Account Deletion Notification"
        message = f"""
        Dear {deleted_user_name},
        
        Your account with User ID: {deleted_user_id} has been deleted from the College Leave Management System.
        
        Account Details:
        - Name: {deleted_user_name}
        - Department: {deleted_user_department}
        - Role: {deleted_user_role}
        
        This action was performed by: {superadmin_user.name} ({superadmin_user.userid})
        
        If you believe this is a mistake, please contact the administration immediately.
        
        Regards,
        College Leave Management System
        """
        
        try:
            # Send notification to user being deleted
            send_mail(
                subject,
                message,
                settings.DEFAULT_FROM_EMAIL,
                [deleted_user_email],
                fail_silently=False,
            )
        except Exception as e:
            # Log email error but continue with deletion
            print(f"Failed to send deletion notification: {str(e)}")
        
        # Delete related leave requests first
        LeaveRequest.objects.filter(user=user_to_delete).delete()
        
        # Now delete the user
        user_to_delete.delete()
        
        # Clear OTP session
        request.session.pop('delete_otp', None)
        request.session.pop('delete_user_id', None)
        request.session.pop('delete_otp_time', None)
        
        messages.success(request, f"User {deleted_user_name} ({deleted_user_id}) has been deleted successfully.")
        return redirect("delete_user")
        
    except UserDetail.DoesNotExist:
        messages.error(request, "User not found. It may have been already deleted.")
        # Clear session
        request.session.pop('delete_otp', None)
        request.session.pop('delete_user_id', None)
        request.session.pop('delete_otp_time', None)
        return redirect("delete_user")
    except Exception as e:
        messages.error(request, f"Error deleting user: {str(e)}")
        return redirect("delete_user")
    
def superadmin_reports(request):
    # Get ALL users including principals, HODs, and faculty
    all_users = UserDetail.objects.exclude(role__iexact='superadmin')
    
    # Get filter parameters - MULTIPLE SELECTIONS
    user_type_list = request.GET.getlist('user_type')
    department_ids = request.GET.getlist('department')
    month_list = request.GET.getlist('month')
    search = request.GET.get('search', '')
    
    # Handle gender checkboxes
    gender_male = request.GET.get('gender_male', 'false') == 'true'
    gender_female = request.GET.get('gender_female', 'false') == 'true'
    
    # Get status checkboxes
    show_approved = request.GET.get('approved', 'false') == 'true'
    show_rejected = request.GET.get('rejected', 'false') == 'true'
    show_pending = request.GET.get('pending', 'false') == 'true'
    
    # Get year
    year = request.GET.get('year', '')
    
    # Build gender filter list
    selected_genders = []
    if gender_male:
        selected_genders.append('Male')
    if gender_female:
        selected_genders.append('Female')
    
    # ========== FILTER USERS ==========
    
    # User Type filter
    if user_type_list:
        user_type_filters = Q()
        for ut in user_type_list:
            if ut == 'principal':
                user_type_filters |= Q(role__iexact='principal')
            elif ut == 'hod':
                user_type_filters |= Q(role__iexact='hod')
            elif ut == 'faculty':
                # 🔴 FIXED: Include both faculty AND clerk
                user_type_filters |= Q(role__iexact='faculty') | Q(role__iexact='clerk')
        
        if user_type_filters:
            all_users = all_users.filter(user_type_filters)
    
    # Department filter
    if department_ids:
        try:
            dept_ids = [int(dept_id) for dept_id in department_ids if dept_id]
            if dept_ids:
                all_users = all_users.filter(department__id__in=dept_ids)
        except (ValueError, TypeError) as e:
            print(f"Department filter error: {e}")
    
    # Gender filter
    if selected_genders:
        all_users = all_users.filter(gender__in=selected_genders)
    
    # Search filter
    if search:
        all_users = all_users.filter(
            Q(name__icontains=search) |
            Q(userid__icontains=search) |
            Q(email__icontains=search)
        )
    
    # ========== VALIDATION LOGIC ==========
    show_filtered_data = False

    # Check if ANY filter is active (EXCEPT search)
    has_any_filter = (
        bool(department_ids) or 
        bool(user_type_list) or 
        bool(selected_genders) or 
        bool(year) or 
        bool(month_list) or 
        show_approved or 
        show_rejected or 
        show_pending
    )

    # Search works independently
    if search:
        show_filtered_data = True
    elif has_any_filter:
        show_filtered_data = True
        
        # Only auto-set year if month or status filters are selected
        if not year and (bool(month_list) or show_approved or show_rejected or show_pending):
            year = str(datetime.now().year)
    else:
        # No filters at all - show empty state with zeros
        show_filtered_data = False
    
    # ========== PREPARE DATA ==========
    # Get all active leave types
    all_leave_types = LeaveType.objects.filter(is_active=True).order_by('code')
    all_leave_types_db = all_leave_types
    
    # Prepare user data with leave counts
    all_users_data = []
    overall_totals = {lt.code: 0 for lt in all_leave_types_db}
    overall_totals['total_leaves'] = 0
    overall_totals['loss_of_pay'] = 0
    
    # Counters
    principal_count = all_users.filter(role__iexact='principal').count()
    hod_count = all_users.filter(role__iexact='hod').count()
    faculty_count = all_users.filter(role__in=['faculty', 'clerk']).count()
    female_count = all_users.filter(gender='Female').count()
    male_count = all_users.filter(gender='Male').count()
    total_lop = 0
    
    for user in all_users:
        # Base query for this user's leaves
        leaves_qs = LeaveRequest.objects.filter(user=user)
        
        # Apply date filters ONLY if showing filtered data
        if show_filtered_data:
            # Year filter
            if year and year != '':
                try:
                    leaves_qs = leaves_qs.filter(from_date__year=int(year))
                except (ValueError, TypeError):
                    pass
            
            # Month filter - MULTIPLE SELECTION
            if month_list:
                try:
                    # Convert to integers
                    month_nums = []
                    for m in month_list:
                        try:
                            month_num = int(m)
                            if 1 <= month_num <= 12:
                                month_nums.append(month_num)
                        except (ValueError, TypeError):
                            pass
                    
                    if month_nums:
                        leaves_qs = leaves_qs.filter(from_date__month__in=month_nums)
                except (ValueError, TypeError):
                    pass
        
        # Apply status filters to leaves
        status_conditions = Q()

        # Only apply status filters if at least one status is selected
        if show_filtered_data and (show_approved or show_rejected or show_pending):
            if show_approved:
                status_conditions |= Q(current_status__in=['approved', 'auto_approved'])
            if show_rejected:
                status_conditions |= Q(current_status='rejected')
            if show_pending:
                status_conditions |= Q(current_status__in=['applied', 'viewed_by_hod', 'viewed_by_principal', 'forwarded', 'remarks'])
            
            if show_approved or show_rejected or show_pending:
                leaves_qs = leaves_qs.filter(status_conditions)
        # If no status selected, don't filter by status at all
        
        # ✅✅✅ CORRECTED: Single leave count calculation block
        leave_counts_list = []
        total_leaves_user = 0

        if show_filtered_data:
            # Get filtered leaves for this user
            filtered_leaves = leaves_qs
            
            for lt in all_leave_types_db:
                # Check gender restrictions
                if lt.gender_specific != 'any':
                    if lt.gender_specific == 'female' and user.gender != 'Female':
                        count = 0
                    elif lt.gender_specific == 'male' and user.gender != 'Male':
                        count = 0
                    else:
                        # Count days from filtered leaves
                        count_result = filtered_leaves.filter(leave_type=lt.code).aggregate(total=Sum('no_of_days'))
                        count = count_result['total'] or 0
                else:
                    # Count days from filtered leaves
                    count_result = filtered_leaves.filter(leave_type=lt.code).aggregate(total=Sum('no_of_days'))
                    count = count_result['total'] or 0
                
                leave_counts_list.append({
                    'code': lt.code,
                    'name': lt.name,
                    'count': count,
                    'gender_specific': lt.gender_specific
                })
                
                # Add to overall totals
                overall_totals[lt.code] += count
                total_leaves_user += count
        else:
            # Not showing filtered data - set all counts to 0
            for lt in all_leave_types_db:
                leave_counts_list.append({
                    'code': lt.code,
                    'name': lt.name,
                    'count': 0,
                    'gender_specific': lt.gender_specific
                })
        
        # Loss of Pay calculation
        loss_of_pay_days = 0
        if show_filtered_data:
            lop_qs = leaves_qs.filter(
                Q(rejection_action='take_leave') | Q(processed_as_lop=True),
                current_status='rejected'
            ).distinct()
            
            # Apply status filter for rejected if selected
            if not show_rejected and (show_approved or show_pending):
                # If rejected not selected but other statuses are, exclude LOP
                pass
            else:
                loss_of_pay_days = lop_qs.aggregate(total=Sum('no_of_days'))['total'] or 0
        
        # Create user data
        user_data = {
            'name': user.name,
            'userid': user.userid,
            'role': user.role.lower(),
            'department': str(user.department) if user.department else "Not Assigned",
            'gender': user.gender,
            'leave_counts_list': leave_counts_list,
            'total_leaves': total_leaves_user,
            'loss_of_pay': loss_of_pay_days,
        }
        
        all_users_data.append(user_data)
        
        # Update overall totals
        overall_totals['total_leaves'] += total_leaves_user
        overall_totals['loss_of_pay'] += loss_of_pay_days
        total_lop += loss_of_pay_days
    
    # Get departments with counts for the summary card
    departments_list = []
    # Get ALL users (excluding superadmin) for department counts
    all_dept_users = UserDetail.objects.exclude(role__iexact='superadmin')

    # Apply only gender filter to department counts (not other filters)
    if selected_genders:
        all_dept_users = all_dept_users.filter(gender__in=selected_genders)

    for dept in Department.objects.filter(is_active=True).order_by('name'):
        dept_users = all_dept_users.filter(department=dept)
        
        # Count users by gender
        male_count = dept_users.filter(gender='Male').count()
        female_count = dept_users.filter(gender='Female').count()
        total_count = male_count + female_count
        
        dept_data = {
            'name': dept.name,
            'male_count': male_count,
            'female_count': female_count,
            'total': total_count,
            'id': dept.id  # Add ID for reference
        }
        departments_list.append(dept_data)
    
    # Get status counts for summary cards
    all_leaves_qs = LeaveRequest.objects.all()
    
    if show_filtered_data:
        # Apply year filter
        if year and year != '':
            try:
                all_leaves_qs = all_leaves_qs.filter(from_date__year=int(year))
            except (ValueError, TypeError):
                pass
        
        # Apply month filter
        if month_list:
            try:
                month_nums = []
                for m in month_list:
                    try:
                        month_num = int(m)
                        if 1 <= month_num <= 12:
                            month_nums.append(month_num)
                    except (ValueError, TypeError):
                        pass
                
                if month_nums:
                    all_leaves_qs = all_leaves_qs.filter(from_date__month__in=month_nums)
            except (ValueError, TypeError):
                pass
        
        # Apply user filters
        if user_type_list or department_ids or selected_genders or search:
            user_filters = Q()
            if user_type_list:
                user_type_q = Q()
                for ut in user_type_list:
                    if ut == 'principal':
                        user_type_q |= Q(user__role__iexact='principal')
                    elif ut == 'hod':
                        user_type_q |= Q(user__role__iexact='hod')
                    elif ut == 'faculty':
                        user_type_q |= Q(user__role__in=['faculty', 'clerk'])
                if user_type_q:
                    user_filters &= user_type_q
            
            if department_ids:
                try:
                    dept_ids = [int(dept_id) for dept_id in department_ids if dept_id]
                    if dept_ids:
                        user_filters &= Q(user__department__id__in=dept_ids)
                except (ValueError, TypeError):
                    pass
            
            if selected_genders:
                user_filters &= Q(user__gender__in=selected_genders)
            
            if search:
                user_filters &= Q(
                    Q(user__name__icontains=search) |
                    Q(user__userid__icontains=search) |
                    Q(user__email__icontains=search)
                )
            
            if user_filters:
                all_leaves_qs = all_leaves_qs.filter(user_filters)
        
        # Apply status filters if selected
        if show_approved or show_rejected or show_pending:
            status_conditions = Q()
            if show_approved:
                status_conditions |= Q(current_status__in=['approved', 'auto_approved'])
            if show_rejected:
                status_conditions |= Q(current_status='rejected')
            if show_pending:
                status_conditions |= Q(current_status__in=['applied', 'viewed_by_hod', 'viewed_by_principal', 'forwarded', 'remarks'])
            all_leaves_qs = all_leaves_qs.filter(status_conditions)
    
    status_counts = {
        'total': all_leaves_qs.count(),
        'approved': all_leaves_qs.filter(current_status__in=['approved', 'auto_approved']).count(),
        'pending': all_leaves_qs.filter(current_status__in=['applied', 'viewed_by_hod', 'viewed_by_principal', 'forwarded', 'remarks']).count(),
        'rejected': all_leaves_qs.filter(current_status='rejected').count(),
    }
    
    # ========== PREPARE CONTEXT ==========
    context = {
        'user': request.session.get('userid'),
        'all_users_data': all_users_data,
        'total_users': len(all_users_data),
        'principal_count': principal_count,
        'hod_count': hod_count,
        'faculty_count': faculty_count,
        'female_count': female_count,
        'male_count': male_count,
        'total_lop': total_lop,
        'overall_totals': overall_totals,
        'selected_filters': {
            'user_type': user_type_list,
            'departments': department_ids,
            'months': month_list,
            'search': search,
            'gender_male': gender_male,
            'gender_female': gender_female,
            'year': year,
            'approved': show_approved,
            'rejected': show_rejected,
            'pending': show_pending,
        },
        'departments': Department.objects.filter(is_active=True).order_by('name'),  # ADD THIS LINE
        'departments_list': departments_list,  # ✅ ADD THIS LINE - IMPORTANT
        'years': list(range(2026, datetime.now().year + 1)),
        'months': [
            ('1', 'January'), ('2', 'February'), ('3', 'March'), ('4', 'April'),
            ('5', 'May'), ('6', 'June'), ('7', 'July'), ('8', 'August'),
            ('9', 'September'), ('10', 'October'), ('11', 'November'), ('12', 'December')
        ],
        'status_counts': status_counts,
        'all_leave_types_db': all_leave_types_db,
        'show_filtered_data': show_filtered_data,
    }
    
    return render(request, 'superadmin_reports.html', context)


def manage_departments(request):
    """Clerk can manage departments"""
    userid = request.session.get("userid")
    if not userid:
        return redirect("login")
    
    try:
        user = UserDetail.objects.get(userid=userid)
        if user.role.lower() not in ["clerk", "superadmin"]:
            messages.error(request, "Only clerks and superadmin can manage departments.")
            return redirect("dashboard")
    except UserDetail.DoesNotExist:
        return redirect("login")
    
    departments = Department.objects.all().order_by('name')
    
    if request.method == "POST":
        # 🔴 CHANGE THIS: Check for 'delete_dept_id' instead of 'delete_department'
        if 'delete_dept_id' in request.POST:  # ← CHANGE THIS LINE
            dept_id = request.POST.get("delete_dept_id")
            try:
                department = Department.objects.get(id=dept_id)
                # Check if any users are assigned to this department
                user_count = UserDetail.objects.filter(department=department).count()
                if user_count > 0:
                    messages.error(request, f"Cannot delete department. {user_count} users are assigned to it.")
                else:
                    dept_name = department.name
                    department.delete()
                    messages.success(request, f"Department '{dept_name}' deleted successfully.")
            except Department.DoesNotExist:
                messages.error(request, "Department not found.")
            # 🔴 ADD THIS: Return redirect to refresh the page after deletion
            return redirect("manage_departments")
        
        elif 'add_department' in request.POST:
            dept_name = request.POST.get("dept_name", "").strip()
            dept_short_name = request.POST.get("dept_short_name", "").strip()
            dept_code = request.POST.get("dept_code", "").strip().upper()
            dept_description = request.POST.get("dept_description", "").strip()
            
            if not dept_name:
                messages.error(request, "Department name is required.")
            elif Department.objects.filter(name=dept_name).exists():
                messages.error(request, "Department with this name already exists.")
            elif dept_short_name and Department.objects.filter(short_name=dept_short_name).exists():
                messages.error(request, "Department with this short name already exists.")
            elif dept_code and Department.objects.filter(code=dept_code).exists():
                messages.error(request, "Department with this code already exists.")
            else:
                department = Department.objects.create(
                    name=dept_name,
                    short_name=dept_short_name if dept_short_name else None,
                    code=dept_code if dept_code else None,
                    description=dept_description,
                    created_by=user,
                    is_active=True
                )
                messages.success(request, f"Department '{dept_name}' added successfully.")
        
        elif 'edit_department' in request.POST:
            dept_id = request.POST.get("dept_id")
            dept_name = request.POST.get("edit_dept_name", "").strip()
            dept_short_name = request.POST.get("edit_dept_short_name", "").strip()
            dept_code = request.POST.get("edit_dept_code", "").strip().upper()
            dept_description = request.POST.get("edit_dept_description", "").strip()
            is_active = request.POST.get("edit_is_active") == "on"
            
            try:
                department = Department.objects.get(id=dept_id)
                # Check for duplicate short name (excluding current department)
                if dept_short_name and Department.objects.filter(short_name=dept_short_name).exclude(id=dept_id).exists():
                    messages.error(request, "Another department with this short name already exists.")
                    return redirect("manage_departments")
                
                department.name = dept_name
                department.short_name = dept_short_name if dept_short_name else None
                department.code = dept_code if dept_code else None
                department.description = dept_description
                department.is_active = is_active
                department.save()
                messages.success(request, f"Department '{dept_name}' updated successfully.")
            except Department.DoesNotExist:
                messages.error(request, "Department not found.")
    
    return render(request, "manage_departments.html", {
        "user": user,
        "departments": departments
    })

def manage_designations(request):
    """Clerk can manage designations"""
    userid = request.session.get("userid")
    if not userid:
        return redirect("login")
    
    try:
        user = UserDetail.objects.get(userid=userid)
        if user.role.lower() not in ["clerk", "superadmin"]:
            messages.error(request, "Only clerks and superadmin can manage designations.")
            return redirect("dashboard")
    except UserDetail.DoesNotExist:
        return redirect("login")
    
    designations = Designation.objects.all().order_by('level', 'name')
    
    if request.method == "POST":
        if 'add_designation' in request.POST:
            desig_name = request.POST.get("desig_name", "").strip()
            desig_category = request.POST.get("desig_category", "academic")
            desig_level = request.POST.get("desig_level", "1")
            desig_description = request.POST.get("desig_description", "").strip()
            
            if not desig_name:
                messages.error(request, "Designation name is required.")
            elif Designation.objects.filter(name=desig_name).exists():
                messages.error(request, "Designation with this name already exists.")
            else:
                designation = Designation.objects.create(
                    name=desig_name,
                    category=desig_category,
                    level=int(desig_level),
                    description=desig_description,
                    created_by=user,
                    is_active=True
                )
                messages.success(request, f"Designation '{desig_name}' added successfully.")
        
        elif 'edit_designation' in request.POST:
            desig_id = request.POST.get("desig_id")
            desig_name = request.POST.get("edit_desig_name", "").strip()
            desig_category = request.POST.get("edit_desig_category", "academic")
            desig_level = request.POST.get("edit_desig_level", "1")
            desig_description = request.POST.get("edit_desig_description", "").strip()
            is_active = request.POST.get("edit_is_active") == "on"
            
            try:
                designation = Designation.objects.get(id=desig_id)
                designation.name = desig_name
                designation.category = desig_category
                designation.level = int(desig_level)
                designation.description = desig_description
                designation.is_active = is_active
                designation.save()
                messages.success(request, f"Designation '{desig_name}' updated successfully.")
            except Designation.DoesNotExist:
                messages.error(request, "Designation not found.")
        
        elif 'delete_designation' in request.POST:
            desig_id = request.POST.get("delete_desig_id")
            try:
                designation = Designation.objects.get(id=desig_id)
                # Check if any users have this designation
                user_count = UserDetail.objects.filter(designation=designation).count()
                if user_count > 0:
                    messages.error(request, f"Cannot delete designation. {user_count} users have this designation.")
                else:
                    desig_name = designation.name
                    designation.delete()
                    messages.success(request, f"Designation '{desig_name}' deleted successfully.")
            except Designation.DoesNotExist:
                messages.error(request, "Designation not found.")
    
    return render(request, "manage_designations.html", {
        "user": user,
        "designations": designations,
        "categories": ['academic', 'administrative', 'technical', 'support']
    })

def manage_leavetypes(request):
    """Clerk can manage leave types"""
    userid = request.session.get("userid")
    if not userid:
        return redirect("login")
    
    try:
        user = UserDetail.objects.get(userid=userid)
        if user.role.lower() not in ["clerk", "superadmin"]:
            messages.error(request, "Only clerks and superadmin can manage leave types.")
            return redirect("dashboard")
    except UserDetail.DoesNotExist:
        return redirect("login")
    
    leavetypes = LeaveType.objects.all().order_by('code')
    departments = Department.objects.filter(is_active=True)
    designations = Designation.objects.filter(is_active=True)
    
    if request.method == "POST":
        if 'add_leavetype' in request.POST:
            # Get all the form fields - FIXED VERSION
            lt_name = request.POST.get("lt_name", "").strip()
            lt_code = request.POST.get("lt_code", "").strip().upper()
            lt_description = request.POST.get("lt_description", "").strip()
            
            # ===== DATE CALCULATION FIELDS =====
            counting_logic = request.POST.get("counting_logic", "exclude_sundays")
            allow_past_dates = request.POST.get("allow_past_dates") == "true"
            past_days_allowed = int(request.POST.get("past_days_allowed", 0))
            allow_future_dates = request.POST.get("allow_future_dates") == "true"
            future_days_allowed = int(request.POST.get("future_days_allowed", 365))
            
            # ===== DURATION FIELDS =====
            min_days_per_application = int(request.POST.get("min_days_per_application", 1))
            max_days_per_application = int(request.POST.get("max_days_per_application", 30))
            
            # ===== ANNUAL LIMIT FIELDS =====
            has_annual_limit = request.POST.get("has_annual_limit") == "true"
            annual_limit_days = int(request.POST.get("annual_limit_days", 0))  # CORRECT FIELD NAME!
            
            # ===== SPECIAL CONDITIONS =====
            requires_approval = request.POST.get("requires_approval") == "true"
            requires_document = request.POST.get("requires_document") == "true"
            can_carry_forward = request.POST.get("can_carry_forward") == "true"
            carry_forward_limit = int(request.POST.get("carry_forward_limit", 0))
            
            # ===== GENDER RESTRICTION =====
            gender_specific = request.POST.get("gender_specific", "any")
            
            # ===== BALANCE IMPACT =====
            balance_impact = request.POST.get("balance_impact", "deducts_balance")
            
            # ===== APPROVAL FLOW =====
            approval_flow = request.POST.get("approval_flow", "hod_principal")
            
            # ===== SPECIAL RESTRICTIONS =====
            cannot_start_sunday = request.POST.get("cannot_start_sunday") == "true"
            cannot_end_sunday = request.POST.get("cannot_end_sunday") == "false"
            consecutive_days_limit = int(request.POST.get("consecutive_days_limit", 0))
            
            if not lt_name or not lt_code:
                messages.error(request, "Leave type name and code are required.")
            elif LeaveType.objects.filter(name=lt_name).exists():
                messages.error(request, "Leave type with this name already exists.")
            elif LeaveType.objects.filter(code=lt_code).exists():
                messages.error(request, "Leave type with this code already exists.")
            else:
                # Create the LeaveType with ALL fields
                leavetype = LeaveType.objects.create(
                    name=lt_name,
                    code=lt_code,
                    description=lt_description,
                    
                    # Date calculation fields
                    counting_logic=counting_logic,
                    allow_past_dates=allow_past_dates,
                    past_days_allowed=past_days_allowed,
                    allow_future_dates=allow_future_dates,
                    future_days_allowed=future_days_allowed,
                    
                    # Duration fields
                    min_days_per_application=min_days_per_application,
                    max_days_per_application=max_days_per_application,
                    
                    # Annual limit fields - CORRECT FIELD NAME
                    has_annual_limit=has_annual_limit,
                    annual_limit_days=annual_limit_days,  # NOT max_days_per_year!
                    
                    # Special conditions
                    requires_approval=requires_approval,
                    requires_document=requires_document,
                    can_carry_forward=can_carry_forward,
                    carry_forward_limit=carry_forward_limit,
                    
                    # Gender restriction
                    gender_specific=gender_specific,
                    
                    # Balance impact
                    balance_impact=balance_impact,
                    
                    # Approval flow
                    approval_flow=approval_flow,
                    
                    # Special restrictions
                    cannot_start_sunday=cannot_start_sunday,
                    cannot_end_sunday=cannot_end_sunday,
                    consecutive_days_limit=consecutive_days_limit,
                    
                    created_by=user,
                    is_active=True
                )
                
                # Add allowed designations and departments
                allowed_designations = request.POST.getlist("allowed_designations[]")
                allowed_departments = request.POST.getlist("allowed_departments[]")
                
                if allowed_designations:
                    leavetype.allowed_designations.set(Designation.objects.filter(id__in=allowed_designations))
                if allowed_departments:
                    leavetype.allowed_departments.set(Department.objects.filter(id__in=allowed_departments))
                
                messages.success(request, f"Leave type '{lt_name}' added successfully.")
        
        elif 'edit_leavetype' in request.POST:
            lt_id = request.POST.get("lt_id")
            lt_name = request.POST.get("edit_lt_name", "").strip()
            lt_code = request.POST.get("edit_lt_code", "").strip().upper()
            lt_description = request.POST.get("edit_lt_description", "").strip()
            # CORRECT FIELD NAME for annual limit
            annual_limit_days = int(request.POST.get("edit_annual_limit_days", "0"))  # CHANGED
            lt_gender = request.POST.get("edit_lt_gender", "any")
            lt_requires_approval = request.POST.get("edit_lt_requires_approval") == "on"
            lt_can_carry_forward = request.POST.get("edit_lt_can_carry_forward") == "on"
            lt_carry_limit = request.POST.get("edit_lt_carry_limit", "0")
            lt_requires_document = request.POST.get("edit_lt_requires_document") == "on"
            is_active = request.POST.get("edit_is_active") == "on"
            
            try:
                leavetype = LeaveType.objects.get(id=lt_id)
                leavetype.name = lt_name
                leavetype.code = lt_code
                leavetype.description = lt_description
                # CORRECT FIELD NAME
                leavetype.annual_limit_days = int(annual_limit_days)  # NOT max_days_per_year!
                leavetype.gender_specific = lt_gender
                leavetype.requires_approval = lt_requires_approval
                leavetype.can_carry_forward = lt_can_carry_forward
                leavetype.carry_forward_limit = int(lt_carry_limit)
                leavetype.requires_document = lt_requires_document
                leavetype.is_active = is_active
                leavetype.save()
                
                # Update allowed designations and departments
                allowed_designations = request.POST.getlist("edit_allowed_designations")
                allowed_departments = request.POST.getlist("edit_allowed_departments")
                
                if allowed_designations:
                    leavetype.allowed_designations.set(Designation.objects.filter(id__in=allowed_designations))
                else:
                    leavetype.allowed_designations.clear()
                
                if allowed_departments:
                    leavetype.allowed_departments.set(Department.objects.filter(id__in=allowed_departments))
                else:
                    leavetype.allowed_departments.clear()
                
                messages.success(request, f"Leave type '{lt_name}' updated successfully.")
            except LeaveType.DoesNotExist:
                messages.error(request, "Leave type not found.")
        
        elif 'delete_leavetype' in request.POST:
            lt_id = request.POST.get("delete_lt_id")
            try:
                leavetype = LeaveType.objects.get(id=lt_id)
                lt_name = leavetype.name
                leavetype.delete()
                messages.success(request, f"Leave type '{lt_name}' deleted successfully.")
            except LeaveType.DoesNotExist:
                messages.error(request, "Leave type not found.")
    
    return render(request, "manage_leavetypes.html", {
        "user": user,
        "leavetypes": leavetypes,
        "departments": departments,
        "designations": designations
    })

def get_leavetype_details(request, leavetype_id):
    """Get leave type details for AJAX"""
    try:
        leavetype = LeaveType.objects.get(id=leavetype_id)
        data = {
            'id': leavetype.id,
            'name': leavetype.name,
            'code': leavetype.code,
            'description': leavetype.description,
            'annual_limit_days': leavetype.annual_limit_days,
            'gender_specific': leavetype.gender_specific,
            'requires_approval': leavetype.requires_approval,
            'can_carry_forward': leavetype.can_carry_forward,
            'carry_forward_limit': leavetype.carry_forward_limit,
            'requires_document': leavetype.requires_document,
            'is_active': leavetype.is_active,
            'allowed_designations': list(leavetype.allowed_designations.values_list('id', flat=True)),
            'allowed_departments': list(leavetype.allowed_departments.values_list('id', flat=True))
        }
        return JsonResponse({'success': True, 'data': data})
    except LeaveType.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Leave type not found'})
    