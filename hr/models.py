
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from parties.models import PersonProfile
from organization.models import Organization, Brand, Department, Position


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Employee(TimeStampedModel):

    is_active = models.BooleanField("فعال", default=True, db_index=True)
    person = models.OneToOneField(
        PersonProfile,
        on_delete=models.PROTECT,
        related_name="employee",
        verbose_name=_("پرونده هویتی"),
    )

    employee_code = models.CharField(
        _("کد پرسنلی"),
        max_length=30,
        unique=True,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_employee_profiles",
        verbose_name="ثبت‌کننده پرونده",
    )
    notes = models.TextField(_("توضیحات"), blank=True)

    class Meta:
        verbose_name = _("کارمند")
        verbose_name_plural = _("کارکنان")
        ordering = ["employee_code"]

    def __str__(self):
        return f"{self.employee_code} - {self.person}"


class Employment(TimeStampedModel):

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    class EmploymentType(models.TextChoices):
        FULL_TIME = "full_time", _("تمام‌وقت")
        PART_TIME = "part_time", _("پاره‌وقت")
        PROJECT = "project", _("پروژه‌ای")
        TEMPORARY = "temporary", _("موقت")
        INTERNSHIP = "internship", _("کارآموز")
        FREELANCE = "freelance", _("آزاد / پیمانکاری")

    class WorkMode(models.TextChoices):
        ONSITE = "onsite", _("حضوری")
        REMOTE = "remote", _("دورکاری")
        HYBRID = "hybrid", _("ترکیبی")

    class CompensationType(models.TextChoices):
        FIXED = "fixed", _("حقوق ثابت")
        HOURLY = "hourly", _("ساعتی")
        PROJECT = "project", _("مبلغ پروژه")
        COMMISSION = "commission", _("پورسانتی")
        TEACHING = "teaching", _("حق‌التدریس")
        VOLUNTEER = "volunteer", _("داوطلبانه")

    class Status(models.TextChoices):
        PLANNED = "planned", _("شروع‌نشده")
        ACTIVE = "active", _("فعال")
        SUSPENDED = "suspended", _("تعلیق‌شده")
        ENDED = "ended", _("پایان‌یافته")

    employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        related_name="employments",
        verbose_name=_("کارمند"),
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="employments",
        verbose_name=_("سازمان"),
    )

    brand = models.ForeignKey(
        Brand,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="employments",
        verbose_name=_("برند"),
    )

    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="employments",
        verbose_name=_("واحد سازمانی"),
    )

    position = models.ForeignKey(
        Position,
        on_delete=models.PROTECT,
        related_name="employments",
        verbose_name=_("سمت"),
    )

    manager = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="subordinates",
        verbose_name=_("مدیر مستقیم"),
    )

    employment_type = models.CharField(
        _("نوع همکاری"),
        max_length=20,
        choices=EmploymentType.choices,
    )

    work_mode = models.CharField(
        _("شیوه انجام کار"),
        max_length=20,
        choices=WorkMode.choices,
        default=WorkMode.ONSITE,
    )

    compensation_type = models.CharField(
        _("نوع پرداخت"),
        max_length=20,
        choices=CompensationType.choices,
    )

    status = models.CharField(
        _("وضعیت همکاری"),
        max_length=20,
        choices=Status.choices,
        default=Status.PLANNED,
    )

    start_date = models.DateField(_("تاریخ شروع"))
    end_date = models.DateField(
        _("تاریخ پایان"),
        null=True,
        blank=True,
    )

    is_primary = models.BooleanField(
        _("همکاری اصلی"),
        default=False,
    )

    notes = models.TextField(_("توضیحات"), blank=True)

    class Meta:
        verbose_name = _("دوره همکاری")
        verbose_name_plural = _("سوابق همکاری")
        ordering = ["-start_date"]
        indexes = [
            models.Index(fields=["employee", "status"]),
            models.Index(fields=["organization", "brand"]),
            models.Index(fields=["department", "status"]),
            models.Index(fields=["start_date", "end_date"]),
        ]

    def clean(self):
        super().clean()

        if self.end_date and self.start_date:
            if self.end_date < self.start_date:
                raise ValidationError(
                    {"end_date": "تاریخ پایان نمی‌تواند قبل از تاریخ شروع باشد."}
                )

        if self.employee_id and not self.employee.is_active and self.status == self.Status.ACTIVE:
            raise ValidationError({"status": "برای همکاری فعال، پرونده پرسنلی کارمند باید فعال باشد."})

        if self.brand_id:
            if self.brand.organization_id != self.organization_id:
                raise ValidationError(
                    {"brand": "این برند متعلق به سازمان انتخاب‌شده نیست."}
                )

        if self.department_id:
            if self.department.organization_id != self.organization_id:
                raise ValidationError(
                    {"department": "واحد انتخاب‌شده متعلق به این سازمان نیست."}
                )

            if self.department.brand_id and self.brand_id:
                if self.department.brand_id != self.brand_id:
                    raise ValidationError(
                        {"department": "این واحد متعلق به برند انتخاب‌شده نیست."}
                    )

        if self.position_id:
            if self.position.organization_id != self.organization_id:
                raise ValidationError(
                    {"position": "این سمت متعلق به سازمان انتخاب‌شده نیست."}
                )

        if self.employee_id and self.is_active and self.status == self.Status.ACTIVE and self.is_primary:
            primary_qs = Employment.objects.filter(
                employee_id=self.employee_id,
                is_active=True,
                status=self.Status.ACTIVE,
                is_primary=True,
            )
            if self.pk:
                primary_qs = primary_qs.exclude(pk=self.pk)
            if primary_qs.exists():
                raise ValidationError({"is_primary": "این کارمند از قبل یک همکاری اصلی فعال دارد."})

        if self.manager_id:
            if self.manager_id == self.pk:
                raise ValidationError(
                    {"manager": "یک دوره همکاری نمی‌تواند مدیر مستقیم خودش باشد."}
                )

            if self.manager.employee_id == self.employee_id:
                raise ValidationError(
                    {"manager": "کارمند نمی‌تواند مدیر مستقیم خودش باشد."}
                )

            if self.manager.organization_id != self.organization_id:
                raise ValidationError(
                    {"manager": "مدیر مستقیم باید متعلق به همین سازمان باشد."}
                )

            if (
                not self.manager.is_active
                or self.manager.status != self.Status.ACTIVE
                or not self.manager.employee.is_active
            ):
                raise ValidationError(
                    {"manager": "مدیر مستقیم باید دارای پرونده و دوره همکاری فعال باشد."}
                )

    def __str__(self):
        return f"{self.employee} - {self.position}"
    

class Education(TimeStampedModel):

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    class Degree(models.TextChoices):
        DIPLOMA = "diploma", _("دیپلم")
        ASSOCIATE = "associate", _("کاردانی")
        BACHELOR = "bachelor", _("کارشناسی")
        MASTER = "master", _("کارشناسی ارشد")
        DOCTORATE = "doctorate", _("دکتری")
        OTHER = "other", _("سایر")

    employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        related_name="educations",
        verbose_name=_("کارمند"),
    )

    degree = models.CharField(
        _("مقطع تحصیلی"),
        max_length=20,
        choices=Degree.choices,
    )

    field_of_study = models.CharField(
        _("رشته تحصیلی"),
        max_length=150,
    )

    institution = models.CharField(
        _("نام دانشگاه یا مؤسسه"),
        max_length=200,
        blank=True,
    )

    graduation_year = models.PositiveSmallIntegerField(
        _("سال فارغ‌التحصیلی"),
        null=True,
        blank=True,
    )

    description = models.TextField(_("توضیحات"), blank=True)

    class Meta:
        verbose_name = _("سابقه تحصیلی")
        verbose_name_plural = _("سوابق تحصیلی")
        ordering = ["-graduation_year"]

    def __str__(self):
        return f"{self.employee} - {self.field_of_study}"


class WorkExperience(TimeStampedModel):

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        related_name="work_experiences",
        verbose_name=_("کارمند"),
    )

    company_name = models.CharField(
        _("نام شرکت یا مجموعه"),
        max_length=200,
    )

    job_title = models.CharField(
        _("عنوان شغلی"),
        max_length=150,
    )

    start_date = models.DateField(_("تاریخ شروع"))
    end_date = models.DateField(
        _("تاریخ پایان"),
        null=True,
        blank=True,
    )

    description = models.TextField(_("شرح فعالیت‌ها"), blank=True)

    class Meta:
        verbose_name = _("سابقه شغلی")
        verbose_name_plural = _("سوابق شغلی")
        ordering = ["-start_date"]

    def clean(self):
        super().clean()

        if self.end_date and self.end_date < self.start_date:
            raise ValidationError(
                {"end_date": "تاریخ پایان نمی‌تواند قبل از تاریخ شروع باشد."}
            )

    def __str__(self):
        return f"{self.company_name} - {self.job_title}"


class WorkShift(TimeStampedModel):
    """A reusable work shift defined inside an organization/brand/unit scope."""

    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="work_shifts", verbose_name="سازمان")
    brand = models.ForeignKey(Brand, on_delete=models.PROTECT, null=True, blank=True, related_name="work_shifts", verbose_name="برند")
    department = models.ForeignKey(Department, on_delete=models.PROTECT, null=True, blank=True, related_name="work_shifts", verbose_name="واحد سازمانی")
    name = models.CharField("عنوان شیفت", max_length=120)
    start_time = models.TimeField("ساعت شروع")
    end_time = models.TimeField("ساعت پایان")
    break_minutes = models.PositiveSmallIntegerField("مدت استراحت (دقیقه)", default=0)
    grace_minutes = models.PositiveSmallIntegerField("مهلت تأخیر (دقیقه)", default=0)
    is_active = models.BooleanField("فعال", default=True, db_index=True)

    class Meta:
        verbose_name = "شیفت کاری"
        verbose_name_plural = "شیفت‌های کاری"
        ordering = ["organization__name", "name"]
        constraints = [models.UniqueConstraint(fields=["organization", "brand", "department", "name"], name="hr_workshift_scope_name_uniq")]

    def clean(self):
        super().clean()
        errors = {}
        if self.brand_id and self.brand.organization_id != self.organization_id:
            errors["brand"] = "برند انتخاب‌شده متعلق به این سازمان نیست."
        if self.department_id:
            if self.department.organization_id != self.organization_id:
                errors["department"] = "واحد انتخاب‌شده متعلق به این سازمان نیست."
            elif self.department.brand_id and self.department.brand_id != self.brand_id:
                errors["department"] = "واحد انتخاب‌شده متعلق به برند انتخاب‌شده نیست."
        if self.start_time == self.end_time:
            errors["end_time"] = "ساعت پایان و شروع نمی‌توانند یکسان باشند."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.name} ({self.start_time} تا {self.end_time})"


class ShiftAssignment(TimeStampedModel):
    class Weekday(models.IntegerChoices):
        SATURDAY = 0, "شنبه"
        SUNDAY = 1, "یکشنبه"
        MONDAY = 2, "دوشنبه"
        TUESDAY = 3, "سه‌شنبه"
        WEDNESDAY = 4, "چهارشنبه"
        THURSDAY = 5, "پنجشنبه"
        FRIDAY = 6, "جمعه"

    employment = models.ForeignKey(Employment, on_delete=models.PROTECT, related_name="shift_assignments", verbose_name="دوره همکاری")
    shift = models.ForeignKey(WorkShift, on_delete=models.PROTECT, related_name="assignments", verbose_name="شیفت")
    weekday = models.PositiveSmallIntegerField("روز هفته", choices=Weekday.choices)
    effective_from = models.DateField("از تاریخ")
    effective_until = models.DateField("تا تاریخ", null=True, blank=True)
    is_active = models.BooleanField("فعال", default=True, db_index=True)

    class Meta:
        verbose_name = "برنامه شیفت"
        verbose_name_plural = "برنامه‌های شیفت"
        ordering = ["weekday", "effective_from"]
        constraints = [models.UniqueConstraint(fields=["employment", "weekday", "effective_from"], name="hr_shift_emp_day_start_uniq")]

    def clean(self):
        super().clean()
        errors = {}
        if self.effective_until and self.effective_until < self.effective_from:
            errors["effective_until"] = "تاریخ پایان نمی‌تواند قبل از تاریخ شروع باشد."
        if self.employment_id and self.shift_id:
            from datetime import date
            overlapping = ShiftAssignment.objects.filter(
                employment_id=self.employment_id, weekday=self.weekday, is_active=True,
                effective_from__lte=self.effective_until or date.max,
            ).filter(Q(effective_until__isnull=True) | Q(effective_until__gte=self.effective_from))
            if self.pk:
                overlapping = overlapping.exclude(pk=self.pk)
            if overlapping.exists():
                errors["effective_from"] = "بازه این برنامه با شیفت فعال دیگری برای همین روز هم‌پوشانی دارد."
            employment = self.employment
            shift = self.shift
            if employment.organization_id != shift.organization_id:
                errors["shift"] = "شیفت و دوره همکاری باید متعلق به یک سازمان باشند."
            elif shift.brand_id and shift.brand_id != employment.brand_id:
                errors["shift"] = "شیفت انتخاب‌شده متعلق به برند این دوره همکاری نیست."
            elif shift.department_id and shift.department_id != employment.department_id:
                errors["shift"] = "شیفت انتخاب‌شده متعلق به واحد این دوره همکاری نیست."
        if errors:
            raise ValidationError(errors)


class AttendanceRecord(TimeStampedModel):
    class Status(models.TextChoices):
        PRESENT = "present", "حاضر"
        LATE = "late", "با تأخیر"
        ABSENT = "absent", "غایب"
        REMOTE = "remote", "دورکار"
        LEAVE = "leave", "مرخصی"
        MISSION = "mission", "مأموریت"

    employment = models.ForeignKey(Employment, on_delete=models.PROTECT, related_name="attendance_records", verbose_name="دوره همکاری")
    work_date = models.DateField("تاریخ کار")
    check_in = models.TimeField("ساعت ورود", null=True, blank=True)
    check_out = models.TimeField("ساعت خروج", null=True, blank=True)
    status = models.CharField("وضعیت حضور", max_length=12, choices=Status.choices, default=Status.PRESENT)
    notes = models.TextField("توضیحات", blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="created_attendance_records", verbose_name="ثبت‌کننده")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="approved_attendance_records", verbose_name="تأییدکننده")
    approved_at = models.DateTimeField("زمان تأیید", null=True, blank=True)

    class Meta:
        verbose_name = "ثبت حضور و غیاب"
        verbose_name_plural = "حضور و غیاب"
        ordering = ["-work_date", "employment__employee__employee_code"]
        constraints = [models.UniqueConstraint(fields=["employment", "work_date"], name="hr_att_emp_workdate_uniq")]
        indexes = [models.Index(fields=["work_date", "status"], name="hr_att_workdate_status_idx")]

    def clean(self):
        super().clean()
        if self.employment_id and self.work_date:
            approved_leave = LeaveRequest.objects.filter(
                employment_id=self.employment_id,
                status=LeaveRequest.Status.APPROVED,
                leave_type__in=[LeaveRequest.LeaveType.ANNUAL, LeaveRequest.LeaveType.SICK, LeaveRequest.LeaveType.UNPAID, LeaveRequest.LeaveType.OTHER],
                start_date__lte=self.work_date,
                end_date__gte=self.work_date,
            ).exists()
            approved_mission = MissionRequest.objects.filter(
                employment_id=self.employment_id,
                status__in=[MissionRequest.Status.APPROVED, MissionRequest.Status.COMPLETED],
                start_date__lte=self.work_date,
                end_date__gte=self.work_date,
            ).exists()
            if approved_leave:
                self.status = self.Status.LEAVE
                self.check_in = self.check_out = None
            elif approved_mission:
                self.status = self.Status.MISSION
                self.check_in = self.check_out = None

            if self.check_in and self.status == self.Status.PRESENT:
                from datetime import datetime, timedelta
                weekday = (self.work_date.weekday() + 2) % 7  # شنبه is 0
                assignments = self.employment.shift_assignments.filter(
                    weekday=weekday, is_active=True, effective_from__lte=self.work_date
                ).filter(Q(effective_until__isnull=True) | Q(effective_until__gte=self.work_date)).select_related("shift")
                assignment = assignments.first()
                if assignment:
                    threshold = datetime.combine(self.work_date, assignment.shift.start_time) + timedelta(minutes=assignment.shift.grace_minutes)
                    check_in_at = datetime.combine(self.work_date, self.check_in)
                    if check_in_at > threshold:
                        self.status = self.Status.LATE
        # Time-only fields cannot determine whether checkout belongs to the next day;
        # overnight shifts are allowed and reconciled against the assigned shift.
        if self.status in (self.Status.ABSENT, self.Status.LEAVE, self.Status.MISSION) and (self.check_in or self.check_out):
            raise ValidationError("برای وضعیت غیبت، مرخصی یا مأموریت، ساعت ورود و خروج ثبت نکنید.")


class LeaveRequest(TimeStampedModel):
    class LeaveType(models.TextChoices):
        ANNUAL = "annual", "استحقاقی"
        SICK = "sick", "استعلاجی"
        UNPAID = "unpaid", "بدون حقوق"
        HOURLY = "hourly", "ساعتی"
        OTHER = "other", "سایر"

    class Status(models.TextChoices):
        DRAFT = "draft", "پیش‌نویس"
        SUBMITTED = "submitted", "در انتظار تأیید"
        APPROVED = "approved", "تأییدشده"
        REJECTED = "rejected", "ردشده"
        CANCELLED = "cancelled", "لغوشده"

    employment = models.ForeignKey(Employment, on_delete=models.PROTECT, related_name="leave_requests", verbose_name="دوره همکاری")
    leave_type = models.CharField("نوع مرخصی", max_length=12, choices=LeaveType.choices)
    start_date = models.DateField("از تاریخ")
    end_date = models.DateField("تا تاریخ")
    start_time = models.TimeField("از ساعت", null=True, blank=True)
    end_time = models.TimeField("تا ساعت", null=True, blank=True)
    reason = models.TextField("علت درخواست", blank=True)
    status = models.CharField("وضعیت", max_length=12, choices=Status.choices, default=Status.SUBMITTED, db_index=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="requested_leaves", verbose_name="درخواست‌کننده")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="reviewed_leaves", verbose_name="بررسی‌کننده")
    reviewed_at = models.DateTimeField("زمان بررسی", null=True, blank=True)
    review_note = models.TextField("یادداشت بررسی", blank=True)

    class Meta:
        verbose_name = "درخواست مرخصی"
        verbose_name_plural = "درخواست‌های مرخصی"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "start_date"], name="hr_leave_status_start_idx")]

    def clean(self):
        super().clean()
        if self.end_date and self.start_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "تاریخ پایان نمی‌تواند قبل از تاریخ شروع باشد."})
        if self.leave_type == self.LeaveType.HOURLY:
            if self.start_date != self.end_date:
                raise ValidationError({"end_date": "مرخصی ساعتی باید در یک روز ثبت شود."})
            if not self.start_time or not self.end_time:
                raise ValidationError("برای مرخصی ساعتی، ساعت شروع و پایان الزامی است.")
            if self.end_time <= self.start_time:
                raise ValidationError({"end_time": "ساعت پایان باید بعد از ساعت شروع باشد."})
        elif self.start_time or self.end_time:
            raise ValidationError("ساعت شروع و پایان فقط برای مرخصی ساعتی ثبت می‌شوند.")
        overlapping = LeaveRequest.objects.filter(
            employment_id=self.employment_id,
            status__in=[self.Status.SUBMITTED, self.Status.APPROVED],
            start_date__lte=self.end_date,
            end_date__gte=self.start_date,
        ) if self.employment_id and self.start_date and self.end_date else LeaveRequest.objects.none()
        if self.pk:
            overlapping = overlapping.exclude(pk=self.pk)
        if overlapping.exists():
            raise ValidationError("این بازه با درخواست مرخصی در انتظار یا تأییدشده دیگری هم‌پوشانی دارد.")
        if self.status == self.Status.APPROVED and not self.reviewed_by_id:
            raise ValidationError({"reviewed_by": "برای تأیید مرخصی، بررسی‌کننده باید مشخص باشد."})


class MissionRequest(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "پیش‌نویس"
        SUBMITTED = "submitted", "در انتظار تأیید"
        APPROVED = "approved", "تأییدشده"
        REJECTED = "rejected", "ردشده"
        COMPLETED = "انجام‌شده"
        CANCELLED = "لغوشده"

    employment = models.ForeignKey(Employment, on_delete=models.PROTECT, related_name="mission_requests", verbose_name="دوره همکاری")
    start_date = models.DateField("تاریخ شروع")
    end_date = models.DateField("تاریخ پایان")
    destination = models.CharField("مقصد مأموریت", max_length=200)
    purpose = models.TextField("هدف و شرح مأموریت")
    estimated_cost = models.DecimalField("هزینه برآوردی", max_digits=16, decimal_places=2, default=0)
    actual_cost = models.DecimalField("هزینه واقعی", max_digits=16, decimal_places=2, null=True, blank=True)
    currency = models.CharField("واحد پول", max_length=10, default="IRR")
    status = models.CharField("وضعیت", max_length=12, choices=Status.choices, default=Status.SUBMITTED, db_index=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="requested_missions", verbose_name="درخواست‌کننده")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="reviewed_missions", verbose_name="بررسی‌کننده")
    reviewed_at = models.DateTimeField("زمان بررسی", null=True, blank=True)
    review_note = models.TextField("یادداشت بررسی", blank=True)

    class Meta:
        verbose_name = "درخواست مأموریت"
        verbose_name_plural = "درخواست‌های مأموریت"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "start_date"], name="hr_mission_status_start_idx")]

    def clean(self):
        super().clean()
        errors = {}
        if self.end_date and self.start_date and self.end_date < self.start_date:
            errors["end_date"] = "تاریخ پایان نمی‌تواند قبل از تاریخ شروع باشد."
        overlapping = MissionRequest.objects.filter(
            employment_id=self.employment_id,
            status__in=[self.Status.SUBMITTED, self.Status.APPROVED, self.Status.COMPLETED],
            start_date__lte=self.end_date,
            end_date__gte=self.start_date,
        ) if self.employment_id and self.start_date and self.end_date else MissionRequest.objects.none()
        if self.pk:
            overlapping = overlapping.exclude(pk=self.pk)
        if overlapping.exists():
            errors["start_date"] = "این بازه با مأموریت در انتظار یا تأییدشده دیگری هم‌پوشانی دارد."
        if self.estimated_cost is not None and self.estimated_cost < 0:
            errors["estimated_cost"] = "هزینه برآوردی نمی‌تواند منفی باشد."
        if self.actual_cost is not None and self.actual_cost < 0:
            errors["actual_cost"] = "هزینه واقعی نمی‌تواند منفی باشد."
        if self.status == self.Status.APPROVED and not self.reviewed_by_id:
            errors["reviewed_by"] = "برای تأیید مأموریت، بررسی‌کننده باید مشخص باشد."
        if errors:
            raise ValidationError(errors)
