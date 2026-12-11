from rest_framework import viewsets

from .models import ProjectDoc
from .serializers import ProjectDocSerializer


class ProjectDocViewSet(viewsets.ModelViewSet):
    """?project=<slug> for one project's docs; &slug=<doc slug> for one of them (the doc page)."""

    serializer_class = ProjectDocSerializer

    def get_queryset(self):
        docs = ProjectDoc.objects.select_related('project')
        project = self.request.query_params.get('project')
        if project:
            docs = docs.filter(project__slug=project)
        slug = self.request.query_params.get('slug')
        if slug:
            docs = docs.filter(slug=slug)
        return docs
