from django.http import HttpResponse, HttpResponseBadRequest
from .models import UserDetail,LeaveRequest,ClassArrangement,LeaveDocument
from django.contrib import messages
from django.contrib.auth.hashers import make_password,check_password
from django.core.mail import send_mail
from django.core.mail import EmailMultiAlternatives
from django.urls import reverse
from django.utils.http import urlsafe_base64_encode,urlsafe_base64_decode
from django.utils.encoding import force_bytes
from django.template.loader import render_to_string
from django.conf import settings
from .utils import token_generator
from django.contrib.auth.decorators import login_required
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.models import User
from .forms import CustomPasswordChangeForm  # 👈 Import the form
from django.contrib.auth import logout
from django.http import JsonResponse
from django.db import IntegrityError
from django.db.models import Sum, Q  # Make sure this is imported
from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.core.exceptions import ValidationError
from django.utils.dateparse import parse_date
from datetime import date, timedelta
import os
from django.core.files.storage import FileSystemStorage
from django.utils import timezone
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
import json
import os
from django.conf import settings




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






def login_view(request):
    if request.method == "POST":
        userid = request.POST.get("userid")
        password = request.POST.get("password")

        try:
            user = UserDetail.objects.get(userid=userid)

            if check_password(password, user.password):  # ✅ Secure password check
                request.session["userid"] = user.userid   # ✅ Save in session

                # Redirect if profile is incomplete
                if not user.name or not user.email:
                    messages.info(request, "Please complete your profile.")
                    return redirect("profile")  # Named URL for profile

                messages.success(request, f"Welcome, {user.name}!")
                return redirect("dashboard")
            else:
                messages.error(request, "Invalid password")

        except UserDetail.DoesNotExist:
            messages.error(request, "User does not exist")

    return render(request, "login.html")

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
    if request.method == "POST":
        userid = request.POST.get("userid")
        name = request.POST.get("name")
        role = request.POST.get("role")

        if UserDetail.objects.filter(userid=userid).exists():
            messages.error(request, "User ID already exists")
        else:
            hashed_password = make_password(userid)  # default password = userid, hashed
            user = UserDetail.objects.create(
                userid=userid,
                name=name,
                role=role,
                password=hashed_password
            )
            messages.success(request, "User registered successfully")
            return redirect("dashboard")
    return render(request, "signup.html")
from django.contrib.auth.hashers import make_password

from django.shortcuts import render, redirect
from django.contrib import messages
from .models import UserDetail, LeaveRequest

def profile_view(request):
    try:
        user = UserDetail.objects.get(userid=request.session.get("userid"))
    except UserDetail.DoesNotExist:
        messages.error(request, "User profile not found. Please contact admin.")
        return redirect("login")

    if request.method == "POST":
        # Get the submitted email
        submitted_email = request.POST.get("email", user.email)
        
        # Check if email is being changed to an existing email (excluding current user)
        if submitted_email != user.email:
            if UserDetail.objects.filter(email=submitted_email).exclude(userid=user.userid).exists():
                messages.error(request, "This email is already registered with another account.")
                return render(request, "profile.html", {"user": user})
        
        # Update only editable fields
        user.name = request.POST.get("name", user.name)
        user.gender = request.POST.get("gender", user.gender)
        user.designation = request.POST.get("designation", user.designation)
        user.department = request.POST.get("department", user.department)
        user.email = submitted_email  # Use the validated email
        user.phone = request.POST.get("phone", user.phone)

        password = request.POST.get("password")
        if password and not check_password(password, user.password):
            user.password = make_password(password)

        try:
            user.save()
            
            # ✅ Refresh session so dashboard gets updated values
            request.session["userid"] = user.userid
            request.session["name"] = user.name
            request.session["CL"] = user.CL
            request.session["CCL"] = user.CCL
            request.session["AL"] = user.AL
            request.session["ML"] = user.ML
            request.session["OD"] = user.OD

            messages.success(request, "Profile updated successfully.")
            return redirect("dashboard")
            
        except IntegrityError:
            messages.error(request, "This email is already registered with another account.")
            return render(request, "profile.html", {"user": user})

    return render(request, "profile.html", {"user": user})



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
        # NEW LOGIC: Allow past dates only for Emergency Leave (EL)
        today = date.today()
        if leave_type.upper() != "EL":  # For non-emergency leaves
            if from_date < today:
                messages.error(request, "From date cannot be in the past for this leave type.")
                return redirect("leave_form", leave_id=leave_id) if leave_id else redirect("leave_form")
        else:  # For Emergency Leave
            # Allow past dates up to 3 days back
            three_days_ago = today - timedelta(days=3)
            if from_date < three_days_ago:
                messages.error(request, "For Emergency Leave, from date cannot be more than 3 days in the past.")
                return redirect("leave_form", leave_id=leave_id) if leave_id else redirect("leave_form")
            if from_date > today:
                messages.error(request, "For Emergency Leave, you cannot select future dates.")
                return redirect("leave_form", leave_id=leave_id) if leave_id else redirect("leave_form")
        
        # Also validate to_date for Emergency Leave
        if leave_type.upper() == "EL" and to_date > today:
            messages.error(request, "For Emergency Leave, to date cannot be in the future.")
            return redirect("leave_form", leave_id=leave_id) if leave_id else redirect("leave_form")

        delta = to_date - from_date
        no_of_days = sum(
            1
            for i in range(delta.days + 1)
            if (from_date + timedelta(days=i)).weekday() != 6  # 6 = Sunday
        )
         # ✅ ADD THIS SUNDAY RANGE VALIDATION RIGHT AFTER no_of_days calculation:
        if leave_type.upper() != "CCL":  # Only restrict Sundays for non-CCL leaves
            current_date = from_date
            sundays_in_range = []
            while current_date <= to_date:
                if current_date.weekday() == 6:  # Sunday
                    sundays_in_range.append(current_date.strftime("%A, %B %d, %Y"))
                current_date += timedelta(days=1)
            
            if sundays_in_range:
                messages.error(request, f"Leave period includes Sundays ({', '.join(sundays_in_range)}) which are not allowed for {leave_type} leave. Please adjust your dates.")
                return redirect("leave_form", leave_id=leave_id) if leave_id else redirect("leave_form")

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
                    # Refresh the user object from database to get current values
                    user.refresh_from_db()

                    leave_type_upper = leave_type.upper()
                    if hasattr(user, leave_type_upper):
                        current_balance = getattr(user, leave_type_upper, 0)
                        setattr(user, leave_type_upper, current_balance + no_of_days)
                        user.save()

                    messages.success(request, f"Your leave has been automatically approved. {no_of_days} days added to {leave_type} balance.")
                else:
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
        "existing_documents": existing_documents  # Add this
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
    current_date = timezone.now().date()

    pending_requests = LeaveRequest.objects.none()
    my_own_leaves = LeaveRequest.objects.none()
    rejected_leave_info = None

    # 3) PRINCIPAL VIEW - Only Principal can approve/reject
    if user_role == "principal":
        # All leaves that need principal's decision (except principal's own leaves)
        others_requests = LeaveRequest.objects.filter(
            forwarded_to_principal=True,  # Leaves forwarded from HOD
            principal_approved="pending",
            to_date__gte=current_date  # 🔴 ADD THIS LINE
        ).exclude(user=user).select_related('user', 'hod').order_by("-created_at")

        # Principal's own leave applications
        my_own_leaves = LeaveRequest.objects.filter(
            user=user,
            to_date__gte=current_date  # 🔴 ADD THIS LINE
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
        # Department leaves for HOD to view (mark as viewed when accessed)
        department_requests = LeaveRequest.objects.filter(
            user__department=user.department,
            forwarded_to_hod=True,
            hod_approved="pending",
            to_date__gte=current_date  # 🔴 ADD THIS LINE  # HOD hasn't taken action yet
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
            to_date__gte=current_date  # 🔴 ADD THIS LINE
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
        # Faculty's own leave applications
        pending_requests = LeaveRequest.objects.filter(
            user=user,
            to_date__gte=current_date  # 🔴 ADD THIS LINE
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

    # ... rest of your dashboard_view function remains the same ...

    # 7) Female check for maternity leave
    is_female = str(user.gender).strip().upper() in ["F", "FEMALE"]



    # In your views.py, find the dashboard_view function
# Replace the remaining leaves calculation section:

    # 8) Calculate remaining leaves (updated calculation)
    approved_leaves = LeaveRequest.objects.filter(
        user=user,
        hod_approved="approved",
        principal_approved="approved"
    )

    # Calculate total leaves taken (CL + EL)
    cl_taken = approved_leaves.filter(leave_type='CL').aggregate(total=Sum('no_of_days'))['total'] or 0
    el_taken = approved_leaves.filter(leave_type='EL').aggregate(total=Sum('no_of_days'))['total'] or 0
    total_leaves_taken = cl_taken + el_taken

    # Change from 13 to 15 days
    remaining_leaves = 15 - total_leaves_taken
    if remaining_leaves < 0:
        remaining_leaves = 0
        # Add excess to LOP
        user.LOP += abs(remaining_leaves)
        user.save()
    
    # 9) Get LOP leaves from user model
    lop_leaves = user.LOP if hasattr(user, 'LOP') else 0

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
            "lop_leaves": lop_leaves
        },
    )

from django.contrib import messages
from django.shortcuts import redirect
from django.db import transaction
from django.db.models import F
# from django.utils import timezone  # if you need now()
# make sure UserDetail, LeaveRequest are imported

from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect
from django.contrib import messages

from django.db.models import F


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

                    # 🔹 Increase leave balance
                    if lt == "CL":
                        UserDetail.objects.filter(pk=applicant.pk).update(CL=F("CL") + days)
                    elif lt == "CCL":
                        UserDetail.objects.filter(pk=applicant.pk).update(CCL=F("CCL") + days)
                    elif lt == "AL":
                        UserDetail.objects.filter(pk=applicant.pk).update(AL=F("AL") + days)
                    elif lt == "ML":
                        UserDetail.objects.filter(pk=applicant.pk).update(ML=F("ML") + days)
                    elif lt == "EL":
                        UserDetail.objects.filter(pk=applicant.pk).update(EL=F("EL") + days)
                    elif lt == "OD":
                        UserDetail.objects.filter(pk=applicant.pk).update(OD=F("OD") + days)
                    else:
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
                    
                    # Mark the leave as processed
                    leave.processed_as_lop = True
                    leave.needs_user_action = False  # Clear the flag
                    leave.rejection_action_taken = True  # Set this flag
                    leave.rejection_action = 'take_leave'
                    leave.save()
                    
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
            # Just clear the flags
            leave.needs_user_action = False
            leave.rejection_action_taken = True
            leave.rejection_action = 'ignore'
            leave.save()
                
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

            # 🔹 Deduct balance
            lt = leave_type.upper()
            if lt == "CL":
                user.CL += no_of_days
            elif lt == "CCL":
                user.CCL += no_of_days
            elif lt == "EL":  # Add Emergency Leave
                user.EL += no_of_days
            elif lt == "AL":
                user.AL += no_of_days
            elif lt == "ML":
                user.ML += no_of_days
            elif lt == "OD":
                user.OD += no_of_days
            else:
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


from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth.decorators import login_required
import logging

logger = logging.getLogger(__name__)

from django.shortcuts import render, redirect, get_object_or_404
from .models import LeaveRequest  # ✅ Correct import
from django.contrib import messages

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
   
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

@csrf_exempt
def keep_alive(request):
    """Simple view to keep session alive"""
    return JsonResponse({'status': 'alive'})

from django.db.models import Q, Count, Sum
from datetime import datetime
from django.shortcuts import render, redirect
from django.contrib import messages
from .models import UserDetail, LeaveRequest
from django.http import JsonResponse
from django.db.models.functions import ExtractYear, ExtractMonth
import json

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
        status_filters |= Q(hod_approved="approved", principal_approved="approved")
    if show_rejected:
        status_filters |= Q(hod_approved="rejected") | Q(principal_approved="rejected")
    
    # Apply the status filter
    if show_approved or show_rejected:
        leave_queryset = leave_queryset.filter(status_filters)
    
    # Get filtered leave history
    leave_history = leave_queryset
    
    # Calculate statistics based on filtered data
    total_leaves = leave_history.count()
    
    # Approved leaves (both HOD and Principal approved)
    approved_leaves = leave_history.filter(
        hod_approved="approved", 
        principal_approved="approved"
    ).count()
    
    # Rejected leaves (either HOD or Principal rejected)
    rejected_leaves = leave_history.filter(
        Q(hod_approved="rejected") | Q(principal_approved="rejected")
    ).count()
    
    # Define all possible leave types from your database
    # First, get all distinct leave types that exist in the database
    existing_leave_types = LeaveRequest.objects.filter(user=user)\
        .values_list('leave_type', flat=True)\
        .distinct()
    
    # If you want to always show specific types even if they have 0 count
    all_leave_types = ['CL', 'AL', 'OD', 'CCL', 'ML', 'LOSS OF PAY']
    
    # Calculate counts by leave type for the table
    leave_type_counts = []
    
    for leave_type in all_leave_types:
        # Filter leaves for this specific type
        type_queryset = leave_history.filter(leave_type=leave_type)
        
        # Count approved leaves for this type
        approved_count = type_queryset.filter(
            hod_approved="approved", 
            principal_approved="approved"
        ).count()
        
        # Count rejected leaves for this type
        rejected_count = type_queryset.filter(
            Q(hod_approved="rejected") | Q(principal_approved="rejected")
        ).count()
        
        # Total count for this type
        total_count = approved_count + rejected_count
        
        # Get detailed leaves for this type
        detailed_leaves = []
        for leave in type_queryset:
            detailed_leaves.append({
                'id': leave.id,
                'from_date': leave.from_date.strftime('%d-%m-%Y'),
                'to_date': leave.to_date.strftime('%d-%m-%Y'),
                'no_of_days': leave.no_of_days,
                'reason': leave.reason,
                'status': 'approved' if leave.hod_approved == 'approved' and leave.principal_approved == 'approved' else 'rejected',
                'applied_on': leave.created_at.strftime('%d-%m-%Y')
            })
        
        leave_type_counts.append({
            'type': leave_type,
            'type_name': get_leave_type_name(leave_type),
            'total': total_count,
            'approved': approved_count,
            'rejected': rejected_count,
            'leaves': detailed_leaves
        })
    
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
    """Convert leave type code to full name"""
    leave_type_names = {
        'CL': 'Casual Leave',
        'AL': 'Annual Leave',
        'OD': 'On Duty',
        'CCL': 'Compensatory Casual Leave',
        'ML': 'Maternity Leave',
        'LOSS OF PAY': 'Loss of Pay'
    }
    return leave_type_names.get(leave_type_code, leave_type_code)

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
        status_filters |= Q(hod_approved="approved", principal_approved="approved")
    if show_rejected:
        status_filters |= Q(hod_approved="rejected") | Q(principal_approved="rejected")
    
    # Apply the status filter
    if show_approved or show_rejected:
        leave_queryset = leave_queryset.filter(status_filters)
    
    # Prepare detailed leaves
    detailed_leaves = []
    for leave in leave_queryset:
        detailed_leaves.append({
            'id': leave.id,
            'from_date': leave.from_date.strftime('%d-%m-%Y'),
            'to_date': leave.to_date.strftime('%d-%m-%Y'),
            'no_of_days': leave.no_of_days,
            'reason': leave.reason,
            'status': 'approved' if leave.hod_approved == 'approved' and leave.principal_approved == 'approved' else 'rejected',
            'applied_on': leave.created_at.strftime('%d-%m-%Y'),
            'hod_status': leave.hod_approved,
            'principal_status': leave.principal_approved,
            'remarks': leave.remarks if hasattr(leave, 'remarks') else ''
        })
    
    return JsonResponse({
        'success': True,
        'leave_type': leave_type,
        'leave_type_name': get_leave_type_name(leave_type),
        'count': len(detailed_leaves),
        'leaves': detailed_leaves
    })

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
    
    # Apply status filters
    status_filters = Q()
    if show_approved:
        status_filters |= Q(hod_approved="approved", principal_approved="approved")
    if show_rejected:
        status_filters |= Q(hod_approved="rejected") | Q(principal_approved="rejected")
    
    if show_approved or show_rejected:
        queryset = queryset.filter(status_filters)
    
    # Aggregate by leave_type
    results = queryset.values('leave_type').annotate(
        total_count=Count('id'),
        approved_count=Count('id', filter=Q(hod_approved="approved", principal_approved="approved")),
        rejected_count=Count('id', filter=Q(hod_approved="rejected") | Q(principal_approved="rejected"))
    ).order_by('leave_type')
    
    # Convert to desired format
    all_leave_types = ['CL', 'AL', 'OD', 'CCL', 'ML', 'LOSS OF PAY']
    leave_type_counts = []
    
    for leave_type in all_leave_types:
        # Find matching result
        match = next((item for item in results if item['leave_type'] == leave_type), None)
        
        if match:
            leave_type_counts.append({
                'type': leave_type,
                'type_name': get_leave_type_name(leave_type),
                'total': match['total_count'],
                'approved': match['approved_count'],
                'rejected': match['rejected_count']
            })
        else:
            leave_type_counts.append({
                'type': leave_type,
                'type_name': get_leave_type_name(leave_type),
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
    
    # Get filter parameters
    userid_filter = request.GET.get('userid', '')
    gender_filter = request.GET.get('gender', '')
    date_range = request.GET.get('date_range', '')
    year_filter = request.GET.get('year', '')
    
    # Get all faculty in the department
    faculty_list = UserDetail.objects.filter(department=user.department, role="faculty")
    
    # Apply filters if provided
    if userid_filter:
        faculty_list = faculty_list.filter(userid__icontains=userid_filter)
    if gender_filter:
        faculty_list = faculty_list.filter(gender=gender_filter)
    
    # Prepare faculty data with leave counts
    faculty_data = []
    years = range(datetime.now().year - 5, datetime.now().year + 1)  # Last 5 years and current year
    
    # Calculate date range if provided
    from_date = None
    to_date = None
    if date_range:
        dates = date_range.split(' to ')
        if len(dates) == 2:
            from_date = datetime.strptime(dates[0], '%Y-%m-%d').date()
            to_date = datetime.strptime(dates[1], '%Y-%m-%d').date()
    
    total_leaves = 0
    female_count = 0
    male_count = 0
    
    for faculty in faculty_list:
        # Base query for this faculty's leaves
        leaves_query = Q(user=faculty)
        
        # Apply date filters if provided
        if from_date and to_date:
            leaves_query &= Q(from_date__gte=from_date) & Q(to_date__lte=to_date)
        if year_filter:
            leaves_query &= Q(from_date__year=year_filter) | Q(to_date__year=year_filter)
        
        # Get approved leaves for this faculty
        approved_leaves = LeaveRequest.objects.filter(
            leaves_query,
            hod_approved='approved',
            principal_approved='approved'
        )
        
        # Count leaves by type
        casual_leaves = approved_leaves.filter(leave_type='CL').aggregate(
            total=Sum('no_of_days')
        )['total'] or 0
        
        sick_leaves = approved_leaves.filter(leave_type='SL').aggregate(
            total=Sum('no_of_days')
        )['total'] or 0
        
        earned_leaves = approved_leaves.filter(leave_type='EL').aggregate(
            total=Sum('no_of_days')
        )['total'] or 0
        
        # Count loss of pay (rejected leaves)
        loss_of_pay = LeaveRequest.objects.filter(
            leaves_query,
            Q(hod_approved='rejected') | Q(principal_approved='rejected')
        ).aggregate(total=Sum('no_of_days'))['total'] or 0
        
        faculty_total = casual_leaves + sick_leaves + earned_leaves
        total_leaves += faculty_total
        
        # Count genders for summary
        if faculty.gender == 'Female':
            female_count += 1
        else:
            male_count += 1
        
        faculty_data.append({
            'name': faculty.name,
            'userid': faculty.userid,
            'gender': faculty.gender,
            'casual_leaves': casual_leaves,
            'sick_leaves': sick_leaves,
            'earned_leaves': earned_leaves,
            'loss_of_pay': loss_of_pay,
            'total_leaves': faculty_total
        })
    
    context = {
        'user': user,
        'faculty_data': faculty_data,
        'years': years,
        'total_leaves': total_leaves,
        'female_count': female_count,
        'male_count': male_count,
    }
    
    return render(request, 'department_reports.html', context)

from django.db.models import Q, Count, Case, When, Value, IntegerField
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from datetime import datetime, timedelta
import calendar

def college_reports(request):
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
    
    # Get all unique departments from users
    departments = UserDetail.objects.exclude(
        Q(department__isnull=True) | Q(department='')
    ).values_list('department', flat=True).distinct()
    
    # Get all leave requests
    leaves = LeaveRequest.objects.select_related('user').all()
    
    # Apply filters
    department_filter = request.GET.get('department', '')
    userid_filter = request.GET.get('userid', '')
    date_range = request.GET.get('date_range', '')
    year_filter = request.GET.get('year', '')
    leave_type_filter = request.GET.get('leave_type', '')
    status_filter = request.GET.get('status', '')
    
    if department_filter:
        leaves = leaves.filter(user__department=department_filter)
    
    if userid_filter:
        leaves = leaves.filter(user__userid__icontains=userid_filter)
    
    if date_range:
        dates = date_range.split(' to ')
        if len(dates) == 2:
            try:
                from_date = datetime.strptime(dates[0], '%Y-%m-%d').date()
                to_date = datetime.strptime(dates[1], '%Y-%m-%d').date()
                leaves = leaves.filter(
                    Q(from_date__gte=from_date) & Q(to_date__lte=to_date)
                )
            except ValueError:
                pass
    
    if year_filter:
        leaves = leaves.filter(
            Q(from_date__year=year_filter) | Q(to_date__year=year_filter)
        )
    
    if leave_type_filter:
        leaves = leaves.filter(leave_type=leave_type_filter)
    
    if status_filter:
        if status_filter == 'approved':
            leaves = leaves.filter(hod_approved='approved', principal_approved='approved')
        elif status_filter == 'pending':
            leaves = leaves.filter(
                Q(hod_approved='pending') | 
                Q(principal_approved='pending') |
                Q(hod_approved='approved', principal_approved='pending')
            )
        elif status_filter == 'rejected':
            leaves = leaves.filter(
                Q(hod_approved='rejected') | 
                Q(principal_approved='rejected')
            )
    
    # Generate academic years (last 5 years and current year)
    current_year = datetime.now().year
    academic_years = range(current_year - 5, current_year + 1)
    
    # Calculate statistics
    total_leaves = leaves.count()
    approved_leaves = leaves.filter(hod_approved='approved', principal_approved='approved').count()
    pending_leaves = leaves.filter(
        Q(hod_approved='pending') | 
        Q(principal_approved='pending') |
        Q(hod_approved='approved', principal_approved='pending')
    ).count()
    rejected_leaves = leaves.filter(
        Q(hod_approved='rejected') | 
        Q(principal_approved='rejected')
    ).count()
    
    # Pagination
    paginator = Paginator(leaves.order_by('-created_at'), 20)  # Show 20 leaves per page
    page = request.GET.get('page')
    
    try:
        leaves_page = paginator.page(page)
    except PageNotAnInteger:
        leaves_page = paginator.page(1)
    except EmptyPage:
        leaves_page = paginator.page(paginator.num_pages)
    
    context = {
        'user': user,
        'departments': departments,
        'academic_years': academic_years,
        'leaves': leaves_page,
        'total_leaves': total_leaves,
        'approved_leaves': approved_leaves,
        'pending_leaves': pending_leaves,
        'rejected_leaves': rejected_leaves,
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
    
    # Mark as viewed based on role
    if user_role == "hod":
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
    # 3) Only HOD and Principal can access
    if user_role not in ["hod", "principal"]:
        messages.error(request, "You are not authorized to access this page.")
        return redirect("dashboard")

    # 4) Get pending requests based on role
    pending_requests = []
    total_pending = 0
    
    if user_role == "hod":
        # HOD can see department leaves
        pending_requests = LeaveRequest.objects.filter(
            user__department=user.department,
            forwarded_to_hod=True,  # Sent to HOD
            hod_approved="pending", # HOD hasn't approved/rejected
            to_date__gte=current_date  # 🔴 ADD THIS LINE
        ).exclude(user=user).select_related('user').order_by("-created_at")
        
        total_pending = pending_requests.count()
        
    elif user_role == "principal":
        # Principal can see all pending leaves
        pending_requests = LeaveRequest.objects.filter(
            Q(forwarded_to_principal=True) | Q(user__role='hod') | Q(user__role='faculty'),
            principal_approved="pending", # Not yet approved/rejected by principal
            to_date__gte=current_date  # 🔴 ADD THIS LINE
        ).select_related('user', 'hod').order_by("-created_at")
        
        total_pending = pending_requests.count()

    # 5) Get current date/time for deadline checks
    
    current_datetime = timezone.now()
    current_date = current_datetime.date()

    context = {
        "user": user,
        "pending_requests": pending_requests,
        "total_pending": total_pending,
        "current_datetime": current_datetime,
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