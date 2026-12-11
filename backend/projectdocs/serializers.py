from django.db.models import Max
from django.utils.text import slugify
from rest_framework import serializers

from catalog.serializers import PlatformBriefSerializer, ProjectBriefSerializer
from .models import Doc

OWNERS = ('project', 'platform')
OWNER_TEXT = {'project': 'This project', 'platform': 'This platform'}


def owner_filter(owner):
    """{'project': p} or {'platform': p}: the docs of the same owner."""
    return {owner._meta.model_name: owner}


def unique_doc_slug(owner, title):
    """`title` slugified, with -2, -3… appended until no other doc of the owner has it."""
    base = slugify(title)[:110].strip('-') or 'doc'
    slug, n = base, 2
    while Doc.objects.filter(**owner_filter(owner), slug=slug).exists():
        slug, n = f'{base}-{n}', n + 1
    return slug


class DocSerializer(serializers.ModelSerializer):
    """A doc belongs to a project or a platform, for good. A new one goes last among its owner's
    docs; its slug comes from the first title and is then kept."""

    project_detail = ProjectBriefSerializer(source='project', read_only=True)
    platform_detail = PlatformBriefSerializer(source='platform', read_only=True)

    class Meta:
        model = Doc
        fields = ['id', 'project', 'project_detail', 'platform', 'platform_detail', 'title', 'slug', 'body',
                  'position', 'updated_at']
        read_only_fields = ['slug', 'position', 'updated_at']
        validators = []             # the title's uniqueness is checked below, with a plain message

    def validate_title(self, value):
        return value.strip()

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if self.instance:
            for field in OWNERS:
                if field in attrs and attrs[field] != getattr(self.instance, field):
                    raise serializers.ValidationError({field: 'A doc stays where it is.'})
            owner_field, owner = self.instance.owner._meta.model_name, self.instance.owner
        else:
            given = [field for field in OWNERS if attrs.get(field)]
            if len(given) != 1:
                raise serializers.ValidationError({'project': 'A doc belongs to a project or a platform: name one.'})
            owner_field, owner = given[0], attrs[given[0]]
        title = attrs.get('title', getattr(self.instance, 'title', ''))
        others = Doc.objects.filter(**{owner_field: owner}, title__iexact=title)
        if self.instance:
            others = others.exclude(pk=self.instance.pk)
        if others.exists():
            raise serializers.ValidationError({'title': f'{OWNER_TEXT[owner_field]} has a doc with that title already.'})
        return attrs

    def create(self, validated_data):
        owner = validated_data.get('project') or validated_data['platform']
        validated_data['slug'] = unique_doc_slug(owner, validated_data['title'])
        last = Doc.objects.filter(**owner_filter(owner)).aggregate(m=Max('position'))['m']
        validated_data['position'] = (last or 0) + 1
        return super().create(validated_data)
