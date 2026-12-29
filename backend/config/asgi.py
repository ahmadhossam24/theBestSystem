import os
from django.core.asgi import get_asgi_application
from django.urls import path
from channels.routing import ProtocolTypeRouter,URLRouter

os.environ.setdefault("DJANGO_SETTINGS_MODULE","config.settings")
http=get_asgi_application()
from operations.stage26_live import LiveConsumer
application=ProtocolTypeRouter({"http":http,"websocket":URLRouter([
    path("ws/v1/teams/<uuid:team_id>/",LiveConsumer.as_asgi()),
])})
