from rest_framework.routers import DefaultRouter

from .views import DocumentViewSet

router = DefaultRouter(trailing_slash=True)
router.register("", DocumentViewSet, basename="documents")

urlpatterns = router.urls
