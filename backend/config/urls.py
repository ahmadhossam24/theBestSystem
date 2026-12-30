from django.urls import path, re_path
from operations.stage24_http import unknown_api
from operations.api import health, ready
from operations import stage24_auth as auth, stage24_org as org, stage24_permissions as perms
from operations import stage25_schema as schema, stage25_query as query, stage25_import_export as io, stage25_lifecycle as life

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
    path("api/v1/teams/<uuid:team_id>/tables/",schema.team_tables),
    path("api/v1/teams/<uuid:team_id>/column-permissions/",perms.permissions),
    path("api/v1/audit/",org.audit_list),
]
for route,view in (("branches",org.branch_lifecycle),("teams",org.team_lifecycle),("users",org.user_lifecycle)):
    for action in ("delete","restore"):
        urlpatterns.append(path(f"api/v1/{route}/<uuid:pk>/{action}/",view,{"action":action}))

urlpatterns += [
    path("api/v1/tables/<uuid:pk>/",schema.table_detail),
    path("api/v1/tables/<uuid:pk>/schema/",schema.schema),
    path("api/v1/tables/<uuid:pk>/columns/",schema.custom),
    path("api/v1/tables/<uuid:pk>/columns/preview/",schema.custom_preview),
    path("api/v1/teams/<uuid:team_id>/shared-columns/",schema.shared),
    path("api/v1/teams/<uuid:team_id>/shared-columns/preview/",schema.shared_preview),
    path("api/v1/tables/<uuid:pk>/query/",query.query),
    path("api/v1/tables/<uuid:pk>/historical/query/",query.query,{"historical":True}),
    path("api/v1/tables/<uuid:pk>/archive/query/",query.archive_query),
    path("api/v1/teams/<uuid:team_id>/rows/by-number/<int:number>/",query.row_number),
    path("api/v1/tables/<uuid:pk>/rows/<uuid:row_id>/history/",query.row_history),
    path("api/v1/tables/<uuid:pk>/rows/<uuid:row_id>/cell/",life.cell),
    path("api/v1/tables/<uuid:pk>/imports/headers/",io.workbook_headers),
    path("api/v1/tables/<uuid:pk>/imports/preview/",io.imports,{"preview":True}),
    path("api/v1/tables/<uuid:pk>/imports/",io.imports),
    path("api/v1/tables/<uuid:pk>/exports/",io.exports),
    path("api/v1/tables/<uuid:pk>/batches/",life.batches),
    path("api/v1/tables/<uuid:pk>/team-view/",query.team_view),
    path("api/v1/tables/<uuid:pk>/team-view/audit/",query.view_audit),
    path("api/v1/teams/<uuid:team_id>/trash/query/",life.trash_query),
    path("api/v1/teams/<uuid:team_id>/trash/restore/preview/",life.trash_restore,{"preview":True}),
    path("api/v1/teams/<uuid:team_id>/trash/restore/",life.trash_restore),
    path("api/v1/teams/<uuid:team_id>/trash/exports/",life.trash_export),
]
for action in ("delete","restore"):
    urlpatterns.append(path(f"api/v1/tables/<uuid:pk>/{action}/",schema.table_lifecycle,{"action":action}))
for route,view in (("transfers",life.transfers),("bulk",life.bulk),("archive",life.archive)):
    urlpatterns.extend([path(f"api/v1/tables/<uuid:pk>/{route}/preview/",view,{"preview":True}),
                        path(f"api/v1/tables/<uuid:pk>/{route}/",view)])

from operations import stage26_work as work,stage26_undo
urlpatterns += [
    path("api/v1/work/me/",work.mine),
    path("api/v1/work/release/",work.release),
    path("api/v1/teams/<uuid:team_id>/live-state/",work.live_state),
    path("api/v1/tables/<uuid:pk>/next-available/",work.next_available),
    path("api/v1/tables/<uuid:pk>/rows/snapshot/",work.visible_snapshot),
    path("api/v1/tables/<uuid:pk>/rows/<uuid:row_id>/undo/",stage26_undo.undo),
]
for action in ("acquire","renew","recover"):
    urlpatterns.append(path(f"api/v1/tables/<uuid:pk>/rows/<uuid:row_id>/work/{action}/",work.action,{"action":action}))

urlpatterns.append(re_path(r"^api/v1/(?P<unmatched>.*)$",unknown_api))
