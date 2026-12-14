from django.conf.urls import include
from django.contrib import admin
from django.urls import path
from django.views.defaults import page_not_found

from about import views as about_views
from accounts import views as accounts_views
from core import views as core_views
from join import views as join_views
from logIn import views as login_views
from lookMasters import views as look_masters_views
from masters import views as masters_views
from requests import views as requests_views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", core_views.home, name="home"),
    path("buzon-correos/", core_views.buzon_correos, name="buzon_correos"),
    path("dashboard/", accounts_views.dashboard, name="dashboard"),
    path(
        "dashboard/buscar-maestros/",
        accounts_views.dashboard_buscarMaestros,
        name="dashboard_buscar_maestros",
    ),
    path("dashboard/curaduria/", accounts_views.admin_curaduria, name="dashboard_curaduria"),
    path("curaduria/", accounts_views.admin_curaduria, name="admin_curaduria"),
    path(
        "curaduria/postulante/<int:maestro_id>/",
        accounts_views.detalle_postulante,
        name="detalle_postulante",
    ),
    path(
        "curaduria/postulante/<int:maestro_id>/carnet/",
        accounts_views.ver_carnet_maestro,
        name="ver_carnet_maestro",
    ),
    path(
        "curaduria/documento/<str:tipo>/<int:doc_id>/",
        accounts_views.ver_documento_privado,
        name="ver_documento_privado",
    ),
    path(
        "curaduria/postulante/<int:maestro_id>/<str:accion>/",
        accounts_views.cambiar_estado_maestro,
        name="cambiar_estado_maestro",
    ),
    path(
        "moderacion/maestros/<int:maestro_id>/<str:accion>/",
        accounts_views.cambiar_estado_maestro,
        name="moderacion_cambiar_estado",
    ),
    path("comercial/catalogo/", accounts_views.comercial_catalogo, name="comercial_catalogo"),
    path("cuenta/seguridad/", accounts_views.cuenta_seguridad, name="cuenta_seguridad"),
    path("register/", login_views.register, name="register"),
    path("login/", login_views.login_view, name="login"),
    path("logout/", login_views.logout_view, name="logout"),
    path("recuperar/", login_views.recuperar_password, name="recuperar_password"),
    path(
        "restablecer/<str:token>/",
        login_views.restablecer_password,
        name="restablecer_password",
    ),
    path("buscarMaestros/", look_masters_views.masters, name="masters"),
    path("about/", about_views.about, name="about"),
    path("ofrecerServicios/", join_views.join, name="join"),
    path("maestro/servicios/", masters_views.maestro_servicios, name="maestro_servicios"),
    path("maestros/<int:maestro_id>/", masters_views.ficha_maestro, name="ficha_maestro"),
    path(
        "cotizaciones/<int:cotizacion_id>/aceptar/",
        requests_views.aceptar_cotizacion_view,
        name="accept_quote",
    ),
    path("solicitudes/", include("requests.urls", namespace="requests")),
    path("test-404/", page_not_found, {"exception": Exception("Vista previa 404")}),
]

handler403 = "core.views.error_403_view"
handler404 = "core.views.error_404_view"