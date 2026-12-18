from django.urls import path

from .consumers import AIConsumer, SpeechConsumer

websocket_urlpatterns = [
    path("ws/ai/", AIConsumer.as_asgi()),
    path("ws/speech/", SpeechConsumer.as_asgi()),
]
