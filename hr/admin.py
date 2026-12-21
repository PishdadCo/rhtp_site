from django.contrib import admin

# Register your models here.

from .models import WorkShift, ShiftAssignment, AttendanceRecord, LeaveRequest, MissionRequest


@admin.register(WorkShift)
class WorkShiftAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "brand", "department", "start_time", "end_time", "is_active")
    list_filter = ("organization", "brand", "is_active")
    search_fields = ("name",)


@admin.register(ShiftAssignment)
class ShiftAssignmentAdmin(admin.ModelAdmin):
    list_display = ("employment", "shift", "weekday", "effective_from", "effective_until", "is_active")
    list_filter = ("weekday", "is_active")


@admin.register(AttendanceRecord)
class AttendanceRecordAdmin(admin.ModelAdmin):
    list_display = ("employment", "work_date", "status", "check_in", "check_out", "approved_by")
    list_filter = ("status", "work_date")
    date_hierarchy = "work_date"


@admin.register(LeaveRequest)
class LeaveRequestAdmin(admin.ModelAdmin):
    list_display = ("employment", "leave_type", "start_date", "end_date", "status", "reviewed_by")
    list_filter = ("status", "leave_type")


@admin.register(MissionRequest)
class MissionRequestAdmin(admin.ModelAdmin):
    list_display = ("employment", "destination", "start_date", "end_date", "status", "reviewed_by")
    list_filter = ("status",)
