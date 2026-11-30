import os

import django
from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'studyplatform.settings')

django.setup()

django_application = get_asgi_application()

import socketio  # noqa: E402

from notebooks.realtime import sio  # noqa: E402

application = socketio.ASGIApp(sio, other_asgi_app=django_application)
