from rest_framework import serializers

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    action_label = serializers.CharField(source="get_action_display", read_only=True)

    class Meta:
        model = AuditLog
        fields = ["id", "timestamp", "username", "action", "action_label", "object_type", "object_id",
                  "description", "ip_address", "user_agent", "metadata"]
