from django.urls import path, re_path
from operations.stage24_http import unknown_api
from operations.api import health, ready
from operations import stage24_auth as auth, stage24_org as org, stage24_permissions as perms

urlpatterns = [
    path("api/v1/health/", health, name="health"),
    path("api/v1/ready/", ready, name="ready"),
    path("api/v1/auth/bootstrap/status/",auth.bootstrap_status),
    path("api/v1/auth/csrf/",auth.csrf),
    path("api/v1/auth/login/",auth.login),
    path("api/v1/auth/logout/",auth.logout),
    path("api/v1/auth/me/",auth.me),
    path("api/v1/branches/",org.branches),
    path("api/v1/branches/<uuid:pk>/",org.branch_detail),
    path("api/v1/teams/",org.teams),
    path("api/v1/teams/<uuid:pk>/",org.team_detail),
    path("api/v1/users/",org.users),
    path("api/v1/users/<uuid:pk>/",org.user_detail),
    path("api/v1/users/<uuid:pk>/password/",org.password),
    path("api/v1/users/<uuid:pk>/historical-access/",org.historical),
    path("api/v1/teams/<uuid:team_id>/agents/",org.agents),
    path("api/v1/teams/<uuid:team_id>/tables/",perms.tables),
    path("api/v1/teams/<uuid:team_id>/column-permissions/",perms.permissions),
    path("api/v1/audit/",org.audit_list),
]
for route,view in (("branches",org.branch_lifecycle),("teams",org.team_lifecycle),("users",org.user_lifecycle)):
    for action in ("delete","restore"):
        urlpatterns.append(path(f"api/v1/{route}/<uuid:pk>/{action}/",view,{"action":action}))

urlpatterns.append(re_path(r"^api/v1/(?P<unmatched>.*)$",unknown_api))
