"""
WSGI config for config project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/6.1/howto/deployment/wsgi/
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()

# Load stations and offline place data now, not on the first request (spec 07). runserver and
# production WSGI servers both import this module at start-up; tests and manage.py commands don't.
from trips.services import warm_up  # noqa: E402

warm_up()
