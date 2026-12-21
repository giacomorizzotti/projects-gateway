from django.db import transaction
from django.db.models import Prefetch
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from . import compose
from .models import Quote, QuoteBlock, QuoteGroup, QuoteItem, QuoteLine, QuoteSettings
from .serializers import (QuoteBlockSerializer, QuoteGroupSerializer, QuoteItemSerializer, QuoteListSerializer,
                          QuoteSerializer, QuoteSettingsSerializer)


def reorder(request, queryset, serializer, what):
    """{"ids": [every row's id, in the new order]} → their positions, 1…n. Groups and blocks both:
    draft quotations then follow the library's new order."""
    ids = request.data.get('ids')
    rows = {row.id: row for row in queryset}
    if not isinstance(ids, list) or sorted(ids) != sorted(rows):
        return Response({'detail': f'Send every {what}’s id, once each.'}, status=status.HTTP_400_BAD_REQUEST)
    with transaction.atomic():
        for position, pk in enumerate(ids, 1):
            if rows[pk].position != position:
                rows[pk].position = position
                rows[pk].save(update_fields=['position'])
        compose.follow_library()
    return Response(serializer(queryset.model.objects.all(), many=True).data)


class QuoteGroupViewSet(viewsets.ModelViewSet):
    """The library's groups. One with blocks can't be deleted: they'd be left in none."""
    queryset = QuoteGroup.objects.all()
    serializer_class = QuoteGroupSerializer

    def destroy(self, request, *args, **kwargs):
        group = self.get_object()
        used = group.blocks.count()
        if used:
            return Response({'detail': f'{used} block{"s are" if used != 1 else " is"} in {group.name}: '
                                       'move or delete them first.'}, status=status.HTTP_400_BAD_REQUEST)
        return super().destroy(request, *args, **kwargs)

    @action(detail=False, methods=['post'])
    def reorder(self, request):
        return reorder(request, QuoteGroup.objects.all(), QuoteGroupSerializer, 'group')


class QuoteBlockViewSet(viewsets.ModelViewSet):
    """The library's blocks, with their default price lines. Deleting one leaves the quotations
    that copied it as they are."""
    serializer_class = QuoteBlockSerializer

    def get_queryset(self):
        return QuoteBlock.objects.select_related('group').prefetch_related('lines')

    @action(detail=False, methods=['post'])
    def reorder(self, request):
        """Every block's id, in the new order (the page moves them within their group)."""
        response = reorder(request, QuoteBlock.objects.all(), QuoteBlockSerializer, 'block')
        if response.status_code == 200:
            response.data = QuoteBlockSerializer(self.get_queryset(), many=True).data
        return response


class QuoteSettingsView(APIView):
    """GET and PATCH the one row of quote settings."""

    def get(self, request):
        return Response(QuoteSettingsSerializer(QuoteSettings.load()).data)

    def patch(self, request):
        serializer = QuoteSettingsSerializer(QuoteSettings.load(), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


ITEMS = Prefetch('items', queryset=QuoteItem.objects.prefetch_related(
    Prefetch('lines', queryset=QuoteLine.objects.all())))


class QuoteViewSet(viewsets.ModelViewSet):
    """Quotations, by number (/api/quotes/Q-2026-001/). The list leaves out the items' text."""
    lookup_field = 'number'
    lookup_value_regex = r'Q-\d{4}-\d+'

    def get_queryset(self):
        return Quote.objects.select_related('client').prefetch_related(ITEMS)

    def get_serializer_class(self):
        return QuoteListSerializer if self.action == 'list' else QuoteSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        quote = serializer.save()
        # Read again, so the items it was made with come out in the answer.
        return Response(QuoteSerializer(self.get_queryset().get(pk=quote.pk)).data, status=status.HTTP_201_CREATED)


class QuoteItemViewSet(viewsets.ModelViewSet):
    """A quotation's items: created from a block, then edited. `?quote=<number>` lists one's."""
    serializer_class = QuoteItemSerializer
    http_method_names = ['get', 'post', 'patch', 'delete', 'head', 'options']

    def get_queryset(self):
        items = QuoteItem.objects.select_related('quote').prefetch_related('lines')
        number = self.request.query_params.get('quote')
        return items.filter(quote__number=number) if number else items

    @action(detail=True, methods=['post'])
    def refresh(self, request, pk=None):
        """Copy it again from its block, keeping its state: its own edits are replaced."""
        item = self.get_object()
        if item.block_id is None:
            return Response({'detail': 'Its block was deleted from the library.'}, status=status.HTTP_400_BAD_REQUEST)
        compose.refresh_item(item)
        return Response(self.get_serializer(self.get_queryset().get(pk=item.pk)).data)
