from django.db import models
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.db.models import Q
import os
from datetime import time
# Replace all hardcoded leave fields with this:
# OR for SQLite/MySQL:
from django.db.models import JSONField
class Department(models.Model):
    name = models.CharField(max_length=100, unique=True)
    short_name = models.CharField(max_length=20, blank=True, null=True)  # Add this line
    code = models.CharField(max_length=10, unique=True, blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"{self.name} ({self.code})" if self.code else self.name


class Designation(models.Model):
    name = models.CharField(max_length=100, unique=True)
    category = models.CharField(max_length=50, choices=[
        ('academic', 'Academic'),
        ('administrative', 'Administrative'),
        ('technical', 'Technical'),
        ('support', 'Support Staff')
    ], default='academic')
    level = models.IntegerField(default=1)
    description = models.TextField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"{self.name} ({self.get_category_display()})"



class UserDetail(models.Model):
    userid = models.CharField(max_length=100, unique=True)
    password = models.CharField(max_length=128)
    name = models.CharField(max_length=100)
    role = models.CharField(max_length=50)  # 'faculty', 'HOD', 'principal', etc.
    gender = models.CharField(max_length=10, null=True, blank=True)
     # CHANGE THESE TO FOREIGN KEYS:
    designation = models.ForeignKey(Designation, on_delete=models.SET_NULL, null=True, blank=True)
    department = models.ForeignKey(Department, on_delete=models.SET_NULL, null=True, blank=True)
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
    LOP = models.IntegerField(default=0)  # Add this field
    # Dynamic leave balances stored as JSON
    leave_balances = JSONField(
        default=dict,
        blank=True,
        help_text="Stores leave balances for each leave type"
    )
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='users_created')
    # Or update it to handle JSON:
    def save(self, *args, **kwargs):
        """Prevent negative leave balances for all leave types"""
        if self.leave_balances:
            # Ensure all balances are non-negative
            for leave_type, balance in list(self.leave_balances.items()):
                if balance < 0:
                    self.leave_balances[leave_type] = 0
        super().save(*args, **kwargs)
    def get_leave_balance(self, leave_type_code):
        """Get balance for a specific leave type"""
        return self.leave_balances.get(leave_type_code.upper(), 0)
    
    def set_leave_balance(self, leave_type_code, value):
        """Set balance for a specific leave type"""
        if not self.leave_balances:
            self.leave_balances = {}
        self.leave_balances[leave_type_code.upper()] = max(value, 0)
    
    def add_to_balance(self, leave_type_code, days):
        """Add days to balance (positive or negative)"""
        current = self.get_leave_balance(leave_type_code)
        self.set_leave_balance(leave_type_code, current + days)
    def __str__(self):
        return f"{self.name} ({self.department})"
class LeaveType(models.Model):
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=10, unique=True)
    description = models.TextField(blank=True, null=True)
    
    # ========== CONDITION-BASED FIELDS ==========
    # 1. Date Calculation Conditions
    COUNTING_CHOICES = [
        ('all_days', 'Count All Days (Include Sundays)'),
        ('exclude_sundays', 'Exclude Sundays'),
        ('exclude_weekends', 'Exclude Weekends (Sat & Sun)'),
        ('working_days', 'Working Days Only (Mon-Fri)'),
    ]
    counting_logic = models.CharField(
        max_length=20,
        choices=COUNTING_CHOICES,
        default='exclude_sundays'
    )
    
    # 2. Date Range Conditions
    allow_past_dates = models.BooleanField(default=False,help_text="Allow applying for past dates?")
    past_days_allowed = models.IntegerField(
        default=0,
        help_text="How many past days can be applied? (0 = today only)"
    )
    
    allow_future_dates = models.BooleanField(default=True)
    future_days_allowed = models.IntegerField(
        default=365,
        help_text="How many future days can be applied?"
    )
    
    # 3. Duration Conditions
    min_days_per_application = models.IntegerField(default=1)
    max_days_per_application = models.IntegerField(default=30)
    
    # 4. Annual Limit Conditions
    has_annual_limit = models.BooleanField(default=True)
    annual_limit_days = models.IntegerField(
        default=0,
        help_text="0 = unlimited, >0 = maximum days per year"
    )
    
    # 5. Special Conditions
    requires_approval = models.BooleanField(default=True)
    requires_document = models.BooleanField(default=False)
    can_carry_forward = models.BooleanField(default=False)
    carry_forward_limit = models.IntegerField(default=0)
    
    # 6. Gender Restriction
    GENDER_CHOICES = [
        ('any', 'Any Gender'),
        ('male', 'Male Only'),
        ('female', 'Female Only'),
    ]
    gender_specific = models.CharField(
        max_length=10,
        choices=GENDER_CHOICES,
        default='any'
    )
    
    # 7. Role/Destination Restrictions
    allowed_designations = models.ManyToManyField(Designation, blank=True)
    allowed_departments = models.ManyToManyField(Department, blank=True)
    
    # 8. Leave Balance Impact
    IMPACT_CHOICES = [
        ('deducts_balance', 'Deducts from Leave Balance'),
        ('no_impact', 'Does Not Affect Balance'),
        ('special_balance', 'Uses Special Balance'),
    ]
    balance_impact = models.CharField(
        max_length=20,
        choices=IMPACT_CHOICES,
        default='deducts_balance'
    )
    
    # 9. Approval Flow
    APPROVAL_FLOW_CHOICES = [
        ('hod_only', 'HOD Approval Only'),
        ('hod_principal', 'HOD then Principal'),
        ('principal_only', 'Principal Only'),
        ('auto_approve', 'Auto Approved'),
        ('superadmin', 'Superadmin Approval'),
    ]
    approval_flow = models.CharField(
        max_length=20,
        choices=APPROVAL_FLOW_CHOICES,
        default='hod_principal'
    )
    
    # 10. Special Restrictions
    cannot_start_sunday = models.BooleanField(
        default=True,
        help_text="Leave cannot start on Sunday"
    )
    cannot_end_sunday = models.BooleanField(
        default=False,
        help_text="Leave cannot end on Sunday"
    )
    consecutive_days_limit = models.IntegerField(
        default=0,
        help_text="Maximum consecutive days allowed (0 = no limit)"
    )
    
    # Status
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(UserDetail, on_delete=models.SET_NULL, null=True, related_name='leavetypes_created')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # Add these fields for dynamic color management:
    card_color = models.CharField(max_length=7, blank=True, null=True)  # User can set custom color
    text_color = models.CharField(max_length=7, blank=True, null=True)  # Optional: text color
    class Meta:
        ordering = ['name']
    def __str__(self):
        return f"{self.name} ({self.code})"
    def get_card_color(self):
        """Get card color, fallback to generated color if not set"""
        if self.card_color:
            return self.card_color
        # Generate a consistent color from the code
        return self.generate_color_from_code()
    
    def generate_color_from_code(self):
        """Generate a consistent color from the leave type code"""
        import hashlib
        
        # Create hash from code
        hash_obj = hashlib.md5(self.code.encode())
        hash_hex = hash_obj.hexdigest()
        
        # Use middle 6 characters for better color distribution
        color_hex = hash_hex[6:12]
        
        # Ensure it's a valid hex color (add #)
        return f'#{color_hex}'

# We need to update Department and Designation after UserDetail is defined
Department.add_to_class('created_by', models.ForeignKey(
    UserDetail, 
    on_delete=models.SET_NULL, 
    null=True, 
    related_name='departments_created'
))

Designation.add_to_class('created_by', models.ForeignKey(
    UserDetail, 
    on_delete=models.SET_NULL, 
    null=True, 
    related_name='designations_created'
))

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
            ('viewed_by_superadmin', 'Viewed by Superadmin'),  # ADD THIS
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
    # In LeaveRequest model, add these fields:
    superadmin = models.ForeignKey(
        UserDetail,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="superadmin_approved_leaves"
    )

    leave_type = models.CharField(max_length=50)  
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
    superadmin_action_taken = models.BooleanField(default=False)
    superadmin_viewed = models.BooleanField(default=False)
    superadmin_viewed_at = models.DateTimeField(null=True, blank=True)
    superadmin_viewed_faculty_leave = models.BooleanField(default=False)
    superadmin_viewed_faculty_leave_at = models.DateTimeField(null=True, blank=True)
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
    superadmin_approved = models.CharField(
    max_length=10,
    choices=STATUS_CHOICES,
    default=PENDING
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)  # Add this line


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
    
    # In LeaveRequest model, add these methods:

    def can_superadmin_take_action(self):
        """Check if Superadmin can take action on this leave"""
        print(f"DEBUG can_superadmin_take_action for leave {self.id}:")
        print(f"  User role: {self.user.role}")
        print(f"  Superadmin action taken: {self.superadmin_action_taken}")
        print(f"  Superadmin approved: {self.superadmin_approved}")
        print(f"  Current status: {self.current_status}")
        
        return (
            self.user.role.upper() == "PRINCIPAL" and
            not self.superadmin_action_taken and
            self.superadmin_approved in ['pending', ''] and
            self.current_status not in ['approved', 'auto_approved', 'rejected']
        )

    def mark_as_viewed_by_superadmin(self):
        """Mark leave as viewed by superadmin"""
        if not self.superadmin_viewed:
            self.superadmin_viewed = True
            self.superadmin_viewed_at = timezone.now()
            self.superadmin_viewed_faculty_leave = True
            self.superadmin_viewed_faculty_leave_at = timezone.now()
            
            # Update status if currently in appropriate state
            if self.current_status in ['applied', 'viewed_by_hod', 'viewed_by_principal', 
                                    'forwarded', 'remarks']:
                self.current_status = 'viewed_by_superadmin'
            return True
        return False

    def save(self, *args, **kwargs):
        """
        Override save to handle the new workflow
        """
        skip_auto_approval = (
            self.user.role.upper() == "PRINCIPAL" and 
            self.superadmin_action_taken
        )
        # ✅ ADD THIS: Check if leave is already rejected - if yes, skip status reset
        is_already_rejected = (
            self.current_status == 'rejected' or 
            self.superadmin_approved == 'rejected' or
            self.principal_approved == 'rejected'
        )
        # ===== 1. AUTO-ASSIGN INITIAL STATUS =====
        if self.pk is None:  # Only for new leaves
            self.current_status = 'applied'
        # In the save() method, add superadmin logic:

        # Add to superadmin viewing section
        if self.superadmin_viewed and not self.superadmin_viewed_at:
            self.superadmin_viewed_at = timezone.now()
            self.superadmin_viewed_faculty_leave = True
            self.superadmin_viewed_faculty_leave_at = timezone.now()
            if self.current_status =='applied':
                self.current_status = 'viewed_by_superadmin'

        # Add superadmin actions
                # Add superadmin actions
        if self.superadmin_approved == 'approved' and not self.superadmin_action_taken:
            self.superadmin_action_taken = True
            self.current_status = 'approved'
            self.superadmin_viewed = True
            self.superadmin_viewed_at = timezone.now()
            # Also mark principal as approved since it's their own leave
            self.principal_approved = 'approved'
            self.principal_action_taken = True
            self.principal = self.user  # Set principal to the user themselves
            
        elif self.superadmin_approved == 'rejected' and not self.superadmin_action_taken:
            self.superadmin_action_taken = True
            self.current_status = 'rejected'
            self.rejected_by = 'Superadmin'
            self.show_rejection_reason_to_faculty = True
            self.needs_user_action = True
            self.superadmin_viewed = True
            self.superadmin_viewed_at = timezone.now()
            # Also mark principal as rejected
            self.principal_approved = 'rejected'
            self.principal_action_taken = True
            self.principal = self.user  # Set principal to the user themselves
    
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
            if not is_already_rejected and self.pk is None:
                self.hod = None
                self.hod_approved = "skipped"
                self.principal = self.user
                # ✅ NEW: Send to superadmin for approval instead of auto-approving
                self.superadmin_action_taken = False  # Superadmin needs to approve
                self.superadmin_approved = "pending"
                self.current_status = 'applied'  # Change from 'approved' to 'applied' or 'viewed_by_superadmin'
                self.principal_approved = "pending"  # ✅ ADD THIS: Principal approval is also pending
        
                # Reset all action flags
                self.hod_action_taken = False
                self.principal_action_taken = False
                self.forwarded_to_principal = True  # ✅ ADD THIS: Should be forwarded to superadmin
                # Ensure it's not auto-approved
                self.is_auto_approved = False
            # If already rejected, keep the rejection status
            elif is_already_rejected:
                # Ensure status stays rejected
                if self.superadmin_approved == 'rejected':
                    self.current_status = 'rejected'
                    self.principal_approved = 'rejected'
                    self.superadmin_action_taken = True
                    self.principal_action_taken = True
        
               # ===== 9. AUTO-APPROVAL CHECK =====
        # Only run auto-approval if NO action has been taken yet
        if self.user.role.upper() != "PRINCIPAL":
            if (not self.principal_action_taken and 
                self.principal_approved == 'pending' and
                self.current_status not in ['approved', 'rejected']):
                if self.from_date:
                    today = timezone.now().date()
                    if today >= self.from_date:
                        current_time = timezone.now().time()
                        deadline_time = time(9, 30)
                        if current_time > deadline_time:
                            self.current_status = 'auto_approved'
                            self.principal_approved = 'approved'
                            self.principal_action_taken = True

        # ===== 10. SUPERADMIN AUTO-APPROVAL CHECK =====
        # # IMPORTANT: Only auto-approve if superadmin hasn't taken action
        # if (self.user.role.upper() == "PRINCIPAL" and 
        #     not self.superadmin_action_taken and
        #     self.superadmin_approved == 'pending' and
        #     self.current_status not in ['approved', 'rejected']):
            
        #     if self.from_date:
        #         today = timezone.now().date()
        #         if today >= self.from_date:
        #             current_time = timezone.now().time()
        #             deadline_time = time(9, 30)
        #             if current_time > deadline_time:
        #                 self.current_status = 'auto_approved'
        #                 self.superadmin_approved = 'approved'
        #                 self.superadmin_action_taken = True
        #                 # Also update principal approval
        #                 self.principal_approved = 'approved'
        #                 self.principal_action_taken = True
        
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

class UserDeletionLog(models.Model):
    deleted_user_id = models.CharField(max_length=50)
    deleted_user_name = models.CharField(max_length=100)
    deleted_by_clerk = models.CharField(max_length=50)
    superadmin_name = models.CharField(max_length=100, blank=True)  # Add this for better tracking
    superadmin_email = models.EmailField(blank=True)  # Add clerk's email
    deletion_time = models.DateTimeField(auto_now_add=True)
    reason = models.TextField(blank=True)
    department = models.CharField(max_length=100, blank=True)  # Add department info
    role = models.CharField(max_length=50, blank=True)  # Add role info
    
    def __str__(self):
        return f"{self.deleted_user_name} ({self.deleted_user_id}) deleted by {self.superadmin_name} on {self.deletion_time.strftime('%Y-%m-%d %H:%M')}"
    
# Add to models.py after UserDeletionLog model

