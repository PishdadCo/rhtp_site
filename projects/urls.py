
from django.urls import path
from . import views

app_name = "projects"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("list/", views.project_list, name="project_list"),
    path("create/", views.project_create, name="project_create"),

    path("<int:pk>/", views.project_detail, name="project_detail"),
    path("<int:pk>/kanban/", views.project_kanban, name="project_kanban"),
    path("<int:pk>/closure/", views.project_closure, name="project_closure"),
    path("<int:pk>/status/", views.project_status_update, name="project_status_update"),
    path("<int:pk>/documents/add/", views.project_document_add, name="project_document_add"),
    path("<int:pk>/invoices/add/", views.project_invoice_add, name="project_invoice_add"),
    path("<int:pk>/edit/", views.project_update, name="project_update"),
    path("<int:pk>/delete/", views.project_delete, name="project_delete"),

    path(
        "<int:project_pk>/members/add/",
        views.member_add,
        name="member_add",
    ),
    path(
        "<int:project_pk>/members/<int:member_pk>/remove/",
        views.member_remove,
        name="member_remove",
    ),

    path(
        "<int:project_pk>/tasks/",
        views.task_list,
        name="task_list",
    ),
    path(
        "<int:project_pk>/tasks/create/",
        views.task_create,
        name="task_create",
    ),
    path("tasks/<int:pk>/", views.task_detail, name="task_detail"),
    path("tasks/<int:pk>/edit/", views.task_update, name="task_update"),
    path("tasks/<int:pk>/move/", views.task_move, name="task_move"),
    path("tasks/<int:pk>/documents/add/", views.task_document_add, name="task_document_add"),
    path("tasks/<int:pk>/dependencies/add/", views.task_dependency_add, name="task_dependency_add"),
    path("tasks/<int:pk>/dependencies/<int:dependency_pk>/remove/", views.task_dependency_remove, name="task_dependency_remove"),
    path(
        "tasks/<int:pk>/status/",
        views.task_change_status,
        name="task_change_status",
    ),
    path("tasks/<int:pk>/delete/", views.task_delete, name="task_delete"),

    path(
        "<int:project_pk>/boards/create/",
        views.board_create,
        name="board_create",
    ),
    path("boards/<int:board_pk>/edit/", views.board_update, name="board_update"),
    path(
        "boards/<int:board_pk>/columns/create/",
        views.column_create,
        name="column_create",
    ),
    path("columns/<int:column_pk>/edit/", views.column_update, name="column_update"),

    path(
        "<int:project_pk>/milestones/create/",
        views.milestone_create,
        name="milestone_create",
    ),
    path(
        "milestones/<int:pk>/edit/",
        views.milestone_update,
        name="milestone_update",
    ),
    path(
        "milestones/<int:pk>/delete/",
        views.milestone_delete,
        name="milestone_delete",
    ),
]
