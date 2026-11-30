from django.utils.translation import gettext
from rest_framework import serializers
from .models import Notebook, Source
from .services.textnorm import clean_summary


class _CleanSummaryMixin:
    def to_representation(self, instance):
        data = super().to_representation(instance)
        if 'gemini_summary' in data:
            data['gemini_summary'] = clean_summary(data['gemini_summary'])
        return data

TEXT_PREVIEW_CHARS = 8000


class SourceSerializer(_CleanSummaryMixin, serializers.ModelSerializer):
    text_preview = serializers.SerializerMethodField()
    text_length = serializers.SerializerMethodField()
    error_message = serializers.SerializerMethodField()

    class Meta:
        model = Source
        fields = [
            'id', 'notebook', 'title', 'file', 'file_type', 'original_filename', 'page_count',
            'text_preview', 'text_length', 'gemini_summary', 'key_points', 'status', 'error_message',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'file', 'original_filename', 'page_count',
            'gemini_summary', 'key_points', 'status', 'error_message', 'created_at', 'updated_at',
        ]

    def get_error_message(self, obj) -> str:
        return gettext(obj.error_message) if obj.error_message else ''

    def get_text_preview(self, obj) -> str:
        return (obj.extracted_text or '')[:TEXT_PREVIEW_CHARS]

    def get_text_length(self, obj) -> int:
        return len(obj.extracted_text or '')


class SourceListSerializer(_CleanSummaryMixin, serializers.ModelSerializer):
    class Meta:
        model = Source
        fields = [
            'id', 'title', 'file_type', 'original_filename', 'page_count', 'status',
            'gemini_summary', 'created_at',
        ]


class NotebookSerializer(serializers.ModelSerializer):
    sources = SourceListSerializer(many=True, read_only=True)
    source_count = serializers.SerializerMethodField()
    member_count = serializers.SerializerMethodField()
    is_owner = serializers.SerializerMethodField()

    class Meta:
        model = Notebook
        fields = [
            'id', 'title', 'description', 'source_count', 'member_count', 'is_owner', 'sources',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['created_at', 'updated_at']

    def get_is_owner(self, obj):
        request = self.context.get('request')
        return bool(request and obj.user_id == request.user.id)

    def get_source_count(self, obj):
        return obj.sources.count()

    def get_member_count(self, obj):
        return obj.members.count()


class NotebookCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notebook
        fields = ['id', 'title', 'description', 'created_at', 'updated_at']
        read_only_fields = ['created_at', 'updated_at']
