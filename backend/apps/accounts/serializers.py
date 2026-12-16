from django.contrib.auth import password_validation
from rest_framework import serializers

from .models import UserMaster, UserSession, UserSettings


class UserSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserSettings
        exclude = ["id", "user"]
        read_only_fields = ["updated_at"]

    def validate_personal_dictionary(self, value):
        if not isinstance(value, list) or not all(isinstance(w, str) for w in value):
            raise serializers.ValidationError("Must be a list of words.")
        cleaned = sorted({w.strip()[:64] for w in value if w.strip()})
        if len(cleaned) > 5000:
            raise serializers.ValidationError("Personal dictionary is limited to 5000 words.")
        return cleaned

    def validate_autosave_interval_seconds(self, value):
        if value is not None and value != 0 and not 5 <= value <= 3600:
            raise serializers.ValidationError("Use 0 to turn autosave off, or 5 to 3600 seconds.")
        return value


class UserSerializer(serializers.ModelSerializer):
    is_administrator = serializers.BooleanField(read_only=True)
    full_display_name = serializers.CharField(read_only=True)

    class Meta:
        model = UserMaster
        fields = ["id", "public_id", "username", "email", "first_name", "last_name", "display_name", "job_title",
                  "department", "role", "is_administrator", "is_active", "full_display_name", "must_change_password",
                  "date_joined", "last_login", "password_changed_at"]
        read_only_fields = ["id", "public_id", "username", "role", "is_active", "date_joined", "last_login",
                            "password_changed_at", "must_change_password"]


class AdminUserSerializer(UserSerializer):
    password = serializers.CharField(write_only=True, required=False, allow_blank=False, style={"input_type": "password"})

    class Meta(UserSerializer.Meta):
        fields = UserSerializer.Meta.fields + ["password"]
        read_only_fields = ["id", "public_id", "date_joined", "last_login", "password_changed_at"]

    def validate_username(self, value):
        qs = UserMaster.objects.filter(username__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A user with that username already exists.")
        return value

    def validate(self, attrs):
        if not self.instance and not attrs.get("password"):
            raise serializers.ValidationError({"password": "Password is required for new users."})
        if attrs.get("password"):
            candidate = UserMaster(username=attrs.get("username", getattr(self.instance, "username", "")),
                                   email=attrs.get("email", ""))
            password_validation.validate_password(attrs["password"], candidate)
        return attrs

    def create(self, validated_data):
        from django.utils import timezone

        password = validated_data.pop("password")
        user = UserMaster(**validated_data)
        user.set_password(password)
        user.password_changed_at = timezone.now()
        user.save()
        return user

    def update(self, instance, validated_data):
        from django.utils import timezone

        password = validated_data.pop("password", None)
        for key, value in validated_data.items():
            setattr(instance, key, value)
        if password:
            instance.set_password(password)
            instance.password_changed_at = timezone.now()
        instance.save()
        return instance


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=256, style={"input_type": "password"})


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(max_length=256)
    new_password = serializers.CharField(max_length=256)

    def validate(self, attrs):
        user = self.context["request"].user
        if not user.check_password(attrs["current_password"]):
            raise serializers.ValidationError({"current_password": "Current password is incorrect."})
        if attrs["current_password"] == attrs["new_password"]:
            raise serializers.ValidationError({"new_password": "New password must differ from the current password."})
        password_validation.validate_password(attrs["new_password"], user)
        return attrs


class UserSessionSerializer(serializers.ModelSerializer):
    current = serializers.SerializerMethodField()

    class Meta:
        model = UserSession
        fields = ["id", "ip_address", "user_agent", "created_at", "last_seen", "current"]

    def get_current(self, obj):
        request = self.context.get("request")
        return bool(request and request.session.session_key == obj.session_key)


class UserLookupSerializer(serializers.ModelSerializer):
    full_display_name = serializers.CharField(read_only=True)

    class Meta:
        model = UserMaster
        fields = ["id", "username", "full_display_name"]
