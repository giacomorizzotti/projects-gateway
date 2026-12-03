from rest_framework import serializers

from catalog.serializers import next_position
from catalog.utils import unique_slug
from .models import Standard


class StandardSerializer(serializers.ModelSerializer):
    """The links are ids, as in the catalog's forms; the page names them from the catalog it has
    loaded. The slug comes from the first title and is then kept; a new section goes last."""

    class Meta:
        model = Standard
        fields = ['id', 'title', 'slug', 'summary', 'body', 'for_every_project', *Standard.LINKS,
                  'position', 'updated_at']
        read_only_fields = ['slug', 'position', 'updated_at']

    def validate_title(self, value):
        return value.strip()

    def validate_summary(self, value):
        return value.strip()

    def create(self, validated_data):
        validated_data['slug'] = unique_slug(Standard, validated_data['title'])
        validated_data['position'] = next_position(Standard.objects.all())
        return super().create(validated_data)
