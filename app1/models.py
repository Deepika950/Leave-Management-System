from django.db import models
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.db.models import Q
import os
from datetime import time


class UserDetail(models.Model):
    userid = models.CharField(max_length=100, unique=True)
    password = models.CharField(max_length=128)
    name = models.CharField(max_length=100)
    role = models.CharField(max_length=50)  # 'faculty', 'HOD', 'principal', etc.
    gender = models.CharField(max_length=10, null=True, blank=True)
    designation = models.CharField(max_length=100, null=True, blank=True)
    department = models.CharField(max_length=100, null=True, blank=True)
    email = models.EmailField(null=True, blank=True, unique=True)
    phone = models.CharField(max_length=20, null=True, blank=True)
    date_of_joining = models.DateField(default=timezone.now)
    last_login = models.DateTimeField(null=True, blank=True)
    profile_picture = models.ImageField(
        upload_to='profile_pictures/',
        null=True,
        blank=True,
        default=None
    )
    # Leave balances
    CL = models.IntegerField(default=0)
    CCL = models.IntegerField(default=0)
    AL = models.IntegerField(default=0)
    ML = models.IntegerField(default=0)
    OD = models.IntegerField(default=0)
    LOP = models.IntegerField(default=0)  # Add this field
    EL = models.IntegerField(default=0)

    def save(self, *args, **kwargs):
        """ ✅ Prevent negative leave balances """
        self.CL = max(self.CL, 0)
        self.CCL = max(self.CCL, 0)
        self.AL = max(self.AL, 0)
        self.ML = max(self.ML, 0)
        self.OD = max(self.OD, 0)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.department})"


class LeaveRequest(models.Model):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    SKIPPED = "skipped"  # ✅ Added for bypass scenarios

    STATUS_CHOICES = [
        (PENDING, "Pending"),
        (APPROVED, "Approved"),
        (REJECTED, "Rejected"),
        (SKIPPED, "Skipped"),
    ]
    
    # 🔹 CURRENT STATUS FIELD - ADD THIS EXACTLY HERE 🔹
    current_status = models.CharField(
        max_length=20,
        default='applied',
        choices=[
            ('applied', 'Applied'),
            ('viewed_by_hod', 'Viewed by HOD'),
            ('viewed_by_principal', 'Viewed by Principal'),
            ('forwarded', 'Forwarded'),
            ('remarks', 'With Remarks'),
            ('approved', 'Approved'),
            ('rejected', 'Rejected'),
            ('auto_approved', 'Auto-Approved'),
        ]
    )

    # 🔹 Applicant (Faculty / HOD / Principal)
    user = models.ForeignKey(
        UserDetail,
        on_delete=models.CASCADE,
        related_name="leave_requests"
    )

    # 🔹 HOD who approves (auto-assigned based on department)
    hod = models.ForeignKey(
        UserDetail,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="hod_approved_leaves"
    )

    # 🔹 Principal who approves
    principal = models.ForeignKey(
        UserDetail,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="principal_approved_leaves"
    )

    leave_type = models.CharField(max_length=50)  # CL, CCL, AL, ML, OD
    from_date = models.DateField()
    to_date = models.DateField()
    no_of_days = models.IntegerField()
    reason = models.TextField()
    contact_details = models.CharField(max_length=255, blank=True, null=True)
    hod_remarks = models.TextField(blank=True, null=True, verbose_name="HOD Remarks")
    hod_responded = models.BooleanField(default=False)
    forwarded_to_hod = models.BooleanField(default=False)
    forwarded_to_principal = models.BooleanField(default=False)
    forwarded_with_remarks = models.BooleanField(default=False)
    
    # 🔹 VIEWING TIMESTAMP FIELDS - ADD THESE 4 FIELDS 🔹
    hod_viewed_at = models.DateTimeField(null=True, blank=True)
    principal_viewed_at = models.DateTimeField(null=True, blank=True)
    hod_viewed_faculty_leave = models.BooleanField(default=False)
    hod_viewed_faculty_leave_at = models.DateTimeField(null=True, blank=True)
    principal_viewed_faculty_leave = models.BooleanField(default=False)  # ADD THIS
    principal_viewed_faculty_leave_at = models.DateTimeField(null=True, blank=True)  # ADD THIS
    
    # 🔹 Track when HOD/Principal take action
    hod_action_taken = models.BooleanField(default=False)
    principal_action_taken = models.BooleanField(default=False)
    action_taken_at = models.DateTimeField(null=True, blank=True)
    can_update_cancel = models.BooleanField(default=True)
    hod_viewed = models.BooleanField(default=False)
    principal_viewed = models.BooleanField(default=False)
    
    # 🔹 Track visibility of remarks
    show_hod_remarks_to_principal = models.BooleanField(default=False)
    show_rejection_reason_to_faculty = models.BooleanField(default=False)
    show_rejection_reason_to_hod = models.BooleanField(default=False)
    
    # 🔹 Rejection handling fields
    needs_user_action = models.BooleanField(default=False)
    processed_as_lop = models.BooleanField(default=False)
    rejection_action_taken = models.BooleanField(default=False)
    rejection_action = models.CharField(
        max_length=20, 
        choices=[('take_leave', 'Take as Loss of Pay'), ('ignore', 'Ignore Rejection')],
        null=True, 
        blank=True
    )
    # 🔹 Visibility flags
    show_rejection_reason_to_faculty = models.BooleanField(default=False)  # ✅ Show to faculty
    # 🔹 Approval status fields
    hod_approved = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default=PENDING
    )
    principal_approved = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default=PENDING
    )

    created_at = models.DateTimeField(auto_now_add=True)

    # 🔹 If rejected
    rejection_reason = models.TextField(null=True, blank=True)
    rejected_by = models.CharField(max_length=50, null=True, blank=True)

    def clean(self):
        """
        Prevent overlapping leave requests for the same user
        """
        if self.pk is None or (self.hod_approved != self.REJECTED and self.principal_approved != self.REJECTED):
            overlapping = LeaveRequest.objects.filter(
                user=self.user,
                from_date__lte=self.to_date,
                to_date__gte=self.from_date,
            ).exclude(
                Q(hod_approved=self.REJECTED) | 
                Q(principal_approved=self.REJECTED) | 
                Q(id=self.id)
            ).exclude(
                Q(needs_user_action=True) |
                Q(processed_as_lop=True)
            ).exists()

            if overlapping:
                raise ValidationError("You already have a leave request during these dates.")
    
    def can_user_update_cancel(self):
        """
        Determine if update/cancel buttons should be enabled
        """
        today = timezone.now().date()
        if self.from_date and today >= self.from_date:
            current_time = timezone.now().time()
            deadline_time = time(9, 30)
            if current_time > deadline_time:
                return False
        
        user_role = (self.user.role or "").strip().upper() if self.user else ""
        
        if user_role == "HOD":
            return (
                self.principal_approved in [self.PENDING, None] and
                not self.principal_action_taken and
                self.current_status not in ['approved', 'rejected', 'auto_approved']
            )
            
        elif user_role == "PRINCIPAL":
            return (
                self.principal_approved == self.PENDING and
                self.current_status != 'auto_approved'
            )
            
        else:  # FACULTY
            return (
                self.current_status in ['applied', 'viewed_by_hod'] and
                not self.hod_action_taken and
                not self.principal_action_taken
            )
    
    # 🔹 ADD THESE 2 NEW METHODS 🔹
    def can_hod_take_action(self):
        """Check if HOD can take action on this leave"""
        return (
            self.current_status in ['applied', 'viewed_by_hod'] and
            not self.hod_action_taken and
            self.user.role.upper() == "FACULTY" and
            (self.hod and self.user.department == self.hod.department)
        )
    
    def can_principal_take_action(self):
        """Check if Principal can take action on this leave"""
        return (
            self.current_status in ['applied', 'viewed_by_hod', 'viewed_by_principal', 'forwarded', 'remarks'] and
            not self.principal_action_taken and
            self.current_status != 'auto_approved'
        )

    def save(self, *args, **kwargs):
        """
        Override save to handle the new workflow
        """
        # ===== 1. AUTO-ASSIGN INITIAL STATUS =====
        if self.pk is None:  # Only for new leaves
            self.current_status = 'applied'
        
        # ===== 2. TRACK HOD VIEWING (BUT DON'T CHANGE STATUS IF HOD ALREADY ACTED) =====
        if self.hod_viewed and not self.hod_viewed_at :
            self.hod_viewed_at = timezone.now()
            self.hod_viewed_faculty_leave = True
            self.hod_viewed_faculty_leave_at = timezone.now()
            # Only set to 'viewed_by_hod' if no HOD action taken yet
            if self.current_status == 'applied':
                self.current_status = 'viewed_by_hod'
        # ===== 3. PRINCIPAL ACTIONS =====
        if self.principal_approved == 'approved' and not self.principal_action_taken:
            self.principal_action_taken = True
            self.current_status = 'approved'
            self.principal_viewed = True
            self.principal_viewed_at = timezone.now()
        
        if self.principal_approved == 'rejected' and not self.principal_action_taken:
            self.principal_action_taken = True
            self.current_status = 'rejected'
            self.rejected_by = 'Principal'
            self.show_rejection_reason_to_faculty = True
            self.needs_user_action = True  # This triggers faculty action
            self.principal_viewed = True
            self.principal_viewed_at = timezone.now()
        # ===== 3. TRACK PRINCIPAL VIEWING (BUT DON'T CHANGE STATUS IF PRINCIPAL ALREADY ACTED) =====
        if self.principal_viewed and not self.principal_viewed_at and not self.principal_action_taken:
            self.principal_viewed_at = timezone.now()
            self.principal_viewed_faculty_leave = True
            self.principal_viewed_faculty_leave_at = timezone.now()
            # Only set to 'viewed_by_principal' if:
            # 1. No principal action taken yet
            # 2. HOD hasn't taken action (not forwarded)
            # 3. Current status is not already a final status
            if (not self.principal_action_taken and 
                not self.hod_action_taken and 
                self.current_status in ['applied', 'viewed_by_hod']):
                self.current_status = 'viewed_by_principal'
            # If HOD has forwarded, keep as 'forwarded' status
            elif self.hod_action_taken and self.current_status in ['forwarded', 'remarks']:
                # Keep current status, don't change to 'viewed_by_principal'
                pass
        
        # ===== 4. HOD ACTIONS =====
        if self.hod_responded and not self.hod_action_taken:
            self.hod_action_taken = True
            self.hod_viewed = True  # Ensure HOD is marked as viewed
            self.hod_viewed_at = timezone.now()
            
            if self.forwarded_with_remarks:
                self.current_status = 'remarks'
                self.hod_remarks = self.hod_remarks or ""  # Ensure remarks exist
            elif self.forwarded_to_principal:
                self.current_status = 'forwarded'
        
        # ===== 5. PRINCIPAL ACTIONS =====
        if self.principal_approved == 'approved' and not self.principal_action_taken:
            self.principal_action_taken = True
            self.current_status = 'approved'
            # Mark as viewed by principal
            self.principal_viewed = True
            self.principal_viewed_at = timezone.now()
        
        if self.principal_approved == 'rejected' and not self.principal_action_taken:
            self.principal_action_taken = True
            self.current_status = 'rejected'
            self.rejected_by = 'Principal'
            self.show_rejection_reason_to_faculty = True
            self.show_rejection_reason_to_hod = True
            # Mark as viewed by principal
            self.principal_viewed = True
            self.principal_viewed_at = timezone.now()
    
    # ... rest of your save method remains the same ...
        
        # ===== 6. AUTO-ASSIGN HOD IF APPLICANT IS FACULTY =====
        if self.user and self.user.role.upper() == "FACULTY":
            if not self.hod:
                self.hod = UserDetail.objects.filter(
                    role="HOD",
                    department=self.user.department
                ).first()
            
            self.forwarded_to_hod = True
            self.forwarded_to_principal = True
            self.hod_approved = self.PENDING
            self.principal_approved = self.PENDING
        
        # ===== 7. IF APPLICANT IS HOD =====
        if self.user and self.user.role.upper() == "HOD":
            self.hod = self.user
            self.hod_approved = "approved"
            self.forwarded_to_principal = True
            if not self.principal_approved:
                self.principal_approved = "pending"
        
        # ===== 8. IF APPLICANT IS PRINCIPAL =====
        if self.user and self.user.role.upper() == "PRINCIPAL":
            self.hod = None
            self.hod_approved = "approved"
            self.principal = self.user
            self.principal_approved = "approved"
            self.current_status = 'approved'
        
        # ===== 9. AUTO-APPROVAL CHECK =====
        if not self.principal_action_taken:
            if self.from_date:
                today = timezone.now().date()
                if today >= self.from_date:
                    current_time = timezone.now().time()
                    deadline_time = time(9, 30)
                    if current_time > deadline_time and self.current_status != 'approved':
                        self.current_status = 'auto_approved'
                        self.principal_approved = 'approved'
                        self.principal_action_taken = True
        
        # ===== 10. SET CAN_UPDATE_CANCEL =====
        self.can_update_cancel = self.can_user_update_cancel()
        
        # ===== 11. SHOW HOD REMARKS TO PRINCIPAL =====
        if self.hod_remarks and self.principal_action_taken:
            self.show_hod_remarks_to_principal = True
        
        # ===== 12. VALIDATION =====
        try:
            if self.pk is None or any(field in kwargs.get('update_fields', []) for field in ['from_date', 'to_date', 'user']):
                self.full_clean()
        except ValidationError as e:
            if 'overlapping' not in str(e).lower() or not (self.hod_approved == self.REJECTED or self.principal_approved == self.REJECTED or self.needs_user_action):
                raise e

        super().save(*args, **kwargs)
    
    def is_auto_approved(self):
        """Check if leave was auto-approved due to deadline passing"""
        if self.current_status == 'auto_approved':
            return True
            
        if self.from_date:
            today = timezone.now().date()
            if today >= self.from_date:
                current_time = timezone.now().time()
                deadline_time = time(9, 30)
                if current_time > deadline_time:
                    return True
        return False

    def __str__(self):
        return f"{self.user.name} - {self.leave_type} ({self.from_date} to {self.to_date})"


class ClassArrangement(models.Model):
    leave_request = models.ForeignKey(
        LeaveRequest, 
        on_delete=models.CASCADE,
        related_name='class_arrangements'
    )
    branch = models.CharField(max_length=50)
    year = models.CharField(max_length=10)
    section = models.CharField(max_length=10)
    period = models.CharField(max_length=10)
    subject = models.CharField(max_length=100)
    covering_faculty = models.CharField(max_length=100)
    
    def __str__(self):
        return f"{self.branch} {self.year}-{self.section} Period {self.period} (Covered by: {self.covering_faculty})"


class LeaveDocument(models.Model):
    leave_request = models.ForeignKey(
        LeaveRequest, 
        on_delete=models.CASCADE,
        related_name='documents'  
    )
    document = models.FileField(upload_to='leave_documents/%Y/%m/%d/')
    file_name = models.CharField(max_length=255)
    file_size = models.IntegerField()
    uploaded_at = models.DateTimeField(auto_now_add=True)
    file_type = models.CharField(max_length=50)

# models.py
from django.db import models
from django.contrib.auth.models import User

class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    profile_picture = models.ImageField(upload_to='profile_pictures/', null=True, blank=True)
    # Add any other profile fields here
    
    def __str__(self):
        return f"{self.user.username}'s Profile"

# Then in views.py you would access it as:
# request.user.profile.profile_picture