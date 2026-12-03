from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from catalog.models import Project
from . import text
from .models import ProjectFacts, Standard, sections_for
from .serializers import StandardSerializer


class StandardViewSet(viewsets.ModelViewSet):
    """The coding standards' sections (the Standards page). `?project=<slug>` lists only the ones
    for that project. Looked up by id, not slug: a section titled "Text" would hide `text/`."""
    serializer_class = StandardSerializer

    def get_queryset(self):
        return Standard.objects.prefetch_related(*Standard.LINKS)

    def list(self, request, *args, **kwargs):
        slug = request.query_params.get('project')
        if not slug:
            return super().list(request, *args, **kwargs)
        mine, _ = sections_for(ProjectFacts(get_object_or_404(Project, slug=slug)))
        return Response(self.get_serializer(mine, many=True).data)

    @action(detail=False, methods=['get'])
    def text(self, request):
        """{"text": …}: the Markdown Claude reads, every section (or `?project=<slug>`: its own)."""
        slug = request.query_params.get('project')
        if slug:
            return Response({'text': text.for_project(get_object_or_404(Project, slug=slug))})
        return Response({'text': text.everything()})

    @action(detail=False, methods=['post'])
    def reorder(self, request):
        """{"ids": [every section's id, in the new order]}."""
        ids = request.data.get('ids')
        sections = {s.id: s for s in Standard.objects.all()}
        if not isinstance(ids, list) or sorted(ids) != sorted(sections):
            return Response({'detail': 'Send every section’s id, once each.'}, status=status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            for position, pk in enumerate(ids, 1):
                if sections[pk].position != position:
                    sections[pk].position = position
                    # Only the position: moving a section isn't an edit (updated_at stays).
                    sections[pk].save(update_fields=['position'])
        return Response(self.get_serializer(self.get_queryset(), many=True).data)
