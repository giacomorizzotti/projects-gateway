from rest_framework import viewsets

from .models import Doc
from .serializers import DocSerializer


class DocViewSet(viewsets.ModelViewSet):
    """?project=<slug> or ?platform=<slug> for one owner's docs; &slug=<doc slug> for one of them
    (the doc page). Without either, every doc (the search palette)."""

    serializer_class = DocSerializer

    def get_queryset(self):
        docs = Doc.objects.select_related('project', 'platform')
        project = self.request.query_params.get('project')
        if project:
            docs = docs.filter(project__slug=project)
        platform = self.request.query_params.get('platform')
        if platform:
            docs = docs.filter(platform__slug=platform)
        slug = self.request.query_params.get('slug')
        if slug:
            docs = docs.filter(slug=slug)
        return docs
