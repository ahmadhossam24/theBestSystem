"""Default DRF auth for future business APIs; Django login alone is not sufficient."""
from rest_framework.authentication import SessionAuthentication
from .stage24_auth import session_actor


class WorkSessionAuthentication(SessionAuthentication):
    def authenticate(self, request):
        actor = session_actor(request._request)
        if actor is None:
            return None
        self.enforce_csrf(request)
        return (actor, None)

    def authenticate_header(self, request):
        return "Session"
