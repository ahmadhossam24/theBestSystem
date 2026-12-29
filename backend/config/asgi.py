import os
from django.core.asgi import get_asgi_application
from channels.routing import ProtocolTypeRouter

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
# No WebSocket consumer is exposed until Stage 26; HTTP session groundwork is now implemented.
application = ProtocolTypeRouter({"http": get_asgi_application()})
