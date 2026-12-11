from django.db.models import Max
from django.utils.text import slugify
from rest_framework import serializers

from catalog.serializers import ProjectBriefSerializer
from .models import ProjectDoc


def unique_doc_slug(project, title):
    """`title` slugified, with -2, -3… appended until no other doc of the project has it."""
    base = slugify(title)[:110].strip('-') or 'doc'
    slug, n = base, 2
    while ProjectDoc.objects.filter(project=project, slug=slug).exists():
        slug, n = f'{base}-{n}', n + 1
    return slug


class ProjectDocSerializer(serializers.ModelSerializer):
    """A new doc goes last in its project; its slug comes from the first title and is then kept."""

    project_detail = ProjectBriefSerializer(source='project', read_only=True)

    class Meta:
        model = ProjectDoc
        fields = ['id', 'project', 'project_detail', 'title', 'slug', 'body', 'position', 'updated_at']
        read_only_fields = ['slug', 'position', 'updated_at']
        validators = []             # the title's uniqueness is checked below, with a plain message

    def validate_title(self, value):
        return value.strip()

    def validate(self, attrs):
        attrs = super().validate(attrs)
        project = attrs.get('project', getattr(self.instance, 'project', None))
        if self.instance and project != self.instance.project:
            raise serializers.ValidationError({'project': 'A doc stays in its project.'})
        title = attrs.get('title', getattr(self.instance, 'title', ''))
        others = ProjectDoc.objects.filter(project=project, title__iexact=title)
        if self.instance:
            others = others.exclude(pk=self.instance.pk)
        if others.exists():
            raise serializers.ValidationError({'title': 'This project has a doc with that title already.'})
        return attrs

    def create(self, validated_data):
        project = validated_data['project']
        validated_data['slug'] = unique_doc_slug(project, validated_data['title'])
        last = ProjectDoc.objects.filter(project=project).aggregate(m=Max('position'))['m']
        validated_data['position'] = (last or 0) + 1
        return super().create(validated_data)
