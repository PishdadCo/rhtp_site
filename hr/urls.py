from django.urls import path
from . import views

app_name = "hr"

urlpatterns = [
    path("", views.HRDashboardView.as_view(), name="dashboard"),
    path("work-shifts/", views.WorkShiftListView.as_view(), name="workshift_list"),
    path("work-shifts/create/", views.WorkShiftCreateView.as_view(), name="workshift_create"),
    path("shift-assignments/", views.ShiftAssignmentListView.as_view(), name="shiftassignment_list"),
    path("shift-assignments/create/", views.ShiftAssignmentCreateView.as_view(), name="shiftassignment_create"),
    path("attendance/", views.AttendanceListView.as_view(), name="attendance_list"),
    path("attendance/create/", views.AttendanceCreateView.as_view(), name="attendance_create"),
    path("attendance/<int:pk>/approve/", views.AttendanceReviewView.as_view(), name="attendance_approve"),
    path("leave/", views.LeaveRequestListView.as_view(), name="leave_list"),
    path("leave/create/", views.LeaveRequestCreateView.as_view(), name="leave_create"),
    path("leave/<int:pk>/<str:decision>/", views.LeaveReviewView.as_view(), name="leave_review"),
    path("missions/", views.MissionRequestListView.as_view(), name="mission_list"),
    path("missions/create/", views.MissionRequestCreateView.as_view(), name="mission_create"),
    path("missions/<int:pk>/<str:decision>/", views.MissionReviewView.as_view(), name="mission_review"),
    path("missions/<int:pk>/complete/", views.MissionCompleteView.as_view(), name="mission_complete"),
    path("brands/<int:brand_pk>/employees/", views.BrandEmployeeListView.as_view(), name="brand_employees"),
    path("employees/", views.EmployeeListView.as_view(), name="employee_list"),
    path("employees/create/", views.EmployeeCreateView.as_view(), name="employee_create"),
    path("employees/<int:pk>/", views.EmployeeDetailView.as_view(), name="employee_detail"),
    path("employees/<int:pk>/edit/", views.EmployeeUpdateView.as_view(), name="employee_update"),
    path("employees/<int:pk>/toggle/", views.EmployeeStatusToggleView.as_view(), name="employee_toggle"),
    # Compatibility alias: this endpoint is POST-only and toggles status; it never deletes.
    path("employees/<int:pk>/delete/", views.EmployeeStatusToggleView.as_view(), name="employee_delete"),

    path("employments/", views.EmploymentListView.as_view(), name="employment_list"),
    path("employments/create/", views.EmploymentCreateView.as_view(), name="employment_create"),
    path("employments/<int:pk>/edit/", views.EmploymentUpdateView.as_view(), name="employment_update"),
    path("employments/<int:pk>/toggle/", views.EmploymentStatusToggleView.as_view(), name="employment_toggle"),
    path("employments/<int:pk>/delete/", views.EmploymentStatusToggleView.as_view(), name="employment_delete"),

    path("educations/", views.EducationListView.as_view(), name="education_list"),
    path("educations/create/", views.EducationCreateView.as_view(), name="education_create"),
    path("educations/<int:pk>/edit/", views.EducationUpdateView.as_view(), name="education_update"),
    path("educations/<int:pk>/toggle/", views.EducationStatusToggleView.as_view(), name="education_toggle"),
    path("educations/<int:pk>/delete/", views.EducationStatusToggleView.as_view(), name="education_delete"),

    path("work-experiences/", views.WorkExperienceListView.as_view(), name="workexperience_list"),
    path("work-experiences/create/", views.WorkExperienceCreateView.as_view(), name="workexperience_create"),
    path("work-experiences/<int:pk>/edit/", views.WorkExperienceUpdateView.as_view(), name="workexperience_update"),
    path("work-experiences/<int:pk>/toggle/", views.WorkExperienceStatusToggleView.as_view(), name="workexperience_toggle"),
    path("work-experiences/<int:pk>/delete/", views.WorkExperienceStatusToggleView.as_view(), name="workexperience_delete"),
]
