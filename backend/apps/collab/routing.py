from django.urls import path

from .consumers import CollabConsumer

websocket_urlpatterns = [path("ws/collab/<uuid:document_id>/", CollabConsumer.as_asgi())]
