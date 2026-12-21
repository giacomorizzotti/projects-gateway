import datetime

from django.db import transaction
from rest_framework import serializers

from catalog.serializers import next_position
from . import compose
from .models import (Quote, QuoteBlock, QuoteBlockLine, QuoteGroup, QuoteItem, QuoteLine, QuoteSettings,
                     shown_lines, totals)

LINE_FIELDS = ['label', 'detail', 'hours', 'amount', 'unit', 'when']


def money(value):
    return f'{value:.2f}'


def totals_data(items):
    """totals() as JSON: amounts as strings with two decimals, like DRF's DecimalFields."""
    return {kind: {key: money(value) for key, value in part.items()} for kind, part in totals(items).items()}


class BlockLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuoteBlockLine
        fields = LINE_FIELDS


class QuoteLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuoteLine
        fields = LINE_FIELDS


class LinesMixin:
    """`lines` is written whole: the list sent replaces the lines there were, in its order."""
    lines_model = None
    lines_parent = None

    def _save_lines(self, parent, lines):
        if lines is None:
            return
        parent.lines.all().delete()
        self.lines_model.objects.bulk_create([
            self.lines_model(**{self.lines_parent: parent}, **line, position=i) for i, line in enumerate(lines, 1)])

    @transaction.atomic
    def create(self, validated_data):
        lines = validated_data.pop('lines', [])
        obj = super().create(validated_data)
        self._save_lines(obj, lines)
        return obj

    @transaction.atomic
    def update(self, instance, validated_data):
        lines = validated_data.pop('lines', None)
        obj = super().update(instance, validated_data)
        self._save_lines(obj, lines)
        return obj


class QuoteGroupSerializer(serializers.ModelSerializer):
    block_count = serializers.SerializerMethodField()

    class Meta:
        model = QuoteGroup
        fields = ['id', 'name', 'position', 'block_count']
        read_only_fields = ['position']

    def get_block_count(self, obj):
        return obj.blocks.count()

    def validate_name(self, value):
        return value.strip()

    def create(self, validated_data):
        validated_data['position'] = next_position(QuoteGroup.objects.all())
        return super().create(validated_data)


class QuoteBlockSerializer(LinesMixin, serializers.ModelSerializer):
    """A block of the library. A new one goes last in its group."""
    lines_model = QuoteBlockLine
    lines_parent = 'block'
    lines = BlockLineSerializer(many=True, required=False)

    class Meta:
        model = QuoteBlock
        fields = ['id', 'group', 'title', 'body', 'always', 'detail_included', 'detail_declined', 'price_heading',
                  'service', 'position', 'updated_at', 'lines']
        read_only_fields = ['position', 'updated_at']
        validators = []             # the title's uniqueness is checked below, with a plain message

    def validate_title(self, value):
        return value.strip()

    def validate(self, attrs):
        attrs = super().validate(attrs)
        group = attrs.get('group', getattr(self.instance, 'group', None))
        title = attrs.get('title', getattr(self.instance, 'title', ''))
        others = QuoteBlock.objects.filter(group=group, title__iexact=title)
        if self.instance:
            others = others.exclude(pk=self.instance.pk)
        if others.exists():
            raise serializers.ValidationError({'title': f'{group} has a block with that title already.'})
        return attrs

    def create(self, validated_data):
        validated_data['position'] = next_position(QuoteBlock.objects.filter(group=validated_data['group']))
        return super().create(validated_data)


class QuoteSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuoteSettings
        fields = ['tax_note', 'validity_days', 'payment_terms']


class QuoteItemSerializer(LinesMixin, serializers.ModelSerializer):
    """One block in one quotation. Created from a block (`quote` and `block`, and its `state`),
    which copies its text and lines; from then on its own text, state and lines are edited."""
    lines_model = QuoteLine
    lines_parent = 'item'
    lines = QuoteLineSerializer(many=True, required=False)
    quote = serializers.SlugRelatedField(slug_field='number', queryset=Quote.objects.all())
    detail = serializers.CharField(read_only=True)
    shown_lines = serializers.SerializerMethodField()

    class Meta:
        model = QuoteItem
        fields = ['id', 'quote', 'block', 'group_name', 'price_heading', 'title', 'body', 'detail_included',
                  'detail_declined', 'state', 'position', 'detail', 'lines', 'shown_lines']
        read_only_fields = ['group_name', 'position']
        # Its text comes from the block when it's added.
        extra_kwargs = {'title': {'required': False}}
        validators = []             # one item per block: checked below, with a plain message

    def get_shown_lines(self, obj):
        return QuoteLineSerializer(shown_lines(obj), many=True).data

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if self.instance:
            for field in ('quote', 'block'):
                if field in attrs and attrs[field] != getattr(self.instance, field):
                    raise serializers.ValidationError({field: 'An item stays in its quotation, from its block.'})
        else:
            if not attrs.get('block'):
                raise serializers.ValidationError({'block': 'Name the block to add.'})
            if QuoteItem.objects.filter(quote=attrs['quote'], block=attrs['block']).exists():
                raise serializers.ValidationError({'block': 'That block is in this quotation already.'})
        return attrs

    def create(self, validated_data):
        # Only what says which block and how: the text and lines come from the block.
        return compose.add_block(validated_data['quote'], validated_data['block'],
                                 validated_data.get('state', QuoteItem.State.INCLUDED))


class QuoteListSerializer(serializers.ModelSerializer):
    client_name = serializers.CharField(source='client.name', read_only=True, default='')
    totals = serializers.SerializerMethodField()

    class Meta:
        model = Quote
        fields = ['id', 'number', 'date', 'client', 'client_name', 'title', 'status', 'totals', 'updated_at']

    def get_totals(self, obj):
        return totals_data(obj.items.all())


class QuoteSerializer(serializers.ModelSerializer):
    """A quotation and its items. Made by compose.new_quote: the number, the client's billing
    details, the settings' defaults and the always-included blocks."""
    client_name = serializers.CharField(source='client.name', read_only=True, default='')
    items = QuoteItemSerializer(many=True, read_only=True)
    totals = serializers.SerializerMethodField()
    date = serializers.DateField(required=False)

    class Meta:
        model = Quote
        fields = ['id', 'number', 'date', 'client', 'client_name', 'billing', 'title', 'intro', 'issuer',
                  'validity_days', 'payment_terms', 'tax_note', 'status', 'created_at', 'updated_at', 'items', 'totals']
        read_only_fields = ['created_at', 'updated_at']
        extra_kwargs = {'number': {'required': False}}

    def get_totals(self, obj):
        return totals_data(obj.items.all())

    def validate_title(self, value):
        return value.strip()

    def validate_number(self, value):
        value = value.strip()
        if not compose.NUMBER.fullmatch(value):
            raise serializers.ValidationError('In the form Q-2026-001: the year, then at least three digits.')
        others = Quote.objects.filter(number=value)
        if self.instance:
            others = others.exclude(pk=self.instance.pk)
        if others.exists():
            raise serializers.ValidationError(f'{value} is another quotation’s number.')
        return value

    def create(self, validated_data):
        # Only the fields sent are here: the rest come from the client and the settings (compose),
        # the number too: a new quotation always gets the next one.
        validated_data.pop('number', None)
        validated_data.setdefault('date', datetime.date.today())
        return compose.new_quote(**validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        number = validated_data.get('number')
        if number and number != instance.number:
            compose.claim_number(number)
        return super().update(instance, validated_data)
