"""Quotes: economic quotations (preventivi) for websites, composed from a library of Markdown
blocks instead of copying the last quotation, which carried one client's name into the next.

The library is QuoteGroup → QuoteBlock → QuoteBlockLine. A block is one section of the text
("Hosting", "Cookie banner") with the "Dettagli:" line it shows when it's included or declined, and its
default price lines. A Quote copies the blocks it uses into QuoteItems, and their lines into
QuoteLines, filling the placeholders (compose.py): editing the library later never changes a
quotation already made. The document is in Italian, like the clients who read it; the app
around it is in English.
"""
from decimal import Decimal

from django.core.validators import MaxLengthValidator
from django.db import models
from django.db.models import Q

from catalog.models import Client, Service
from standards.models import no_secrets

MAX_TEXT = 50_000           # characters: a long block is a few thousand
MAX_DETAIL = 2_000


def text_field(limit=MAX_TEXT):
    return models.TextField(blank=True, validators=[no_secrets, MaxLengthValidator(limit)])


class Unit(models.TextChoices):
    ONCE = 'once', 'One-off'
    YEAR = 'year', 'Per year'
    MONTH = 'month', 'Per month'


class When(models.TextChoices):
    """Which state of its section a price line belongs to. Most lines are the work itself
    (included, or optional); a declined section may show a line of its own, such as the €0
    "Non è previsto un piano di hosting." of the quotations so far."""
    INCLUDED = 'included', 'When included'
    DECLINED = 'declined', 'When declined'
    BOTH = 'both', 'Either way'


class QuoteGroup(models.Model):
    """The text's sections (Come lavoriamo, Infrastruttura tecnica…), in their order. A group with
    blocks can't be deleted (PROTECT): they'd be left in none."""

    name = models.CharField(max_length=80, unique=True, validators=[no_secrets])
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['position', 'name']

    def __str__(self):
        return self.name


class PriceLine(models.Model):
    label = models.CharField(max_length=120, validators=[no_secrets])
    detail = text_field(MAX_DETAIL)
    # Optional: the quotations so far never filled the column, so it shows only when a line has hours.
    hours = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    # Negative for a discount.
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0'))
    unit = models.CharField(max_length=10, choices=Unit.choices, default=Unit.ONCE)
    when = models.CharField(max_length=10, choices=When.choices, default=When.INCLUDED)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        abstract = True
        ordering = ['position', 'id']

    def __str__(self):
        return self.label


class QuoteBlock(models.Model):
    group = models.ForeignKey(QuoteGroup, on_delete=models.PROTECT, related_name='blocks')
    title = models.CharField(max_length=120, validators=[no_secrets])
    body = text_field()
    # In every new quotation, included: the text that's always there ("Come lavoriamo", "Credits").
    always = models.BooleanField(default=False)
    detail_included = text_field(MAX_DETAIL)
    detail_declined = text_field(MAX_DETAIL)
    # The price table's heading for this block's lines, when it isn't the group's name: in the
    # quotations so far, the "Come lavoriamo" blocks price under "Design" and "Sviluppo".
    price_heading = models.CharField(max_length=80, blank=True, validators=[no_secrets])
    service = models.ForeignKey(Service, null=True, blank=True, on_delete=models.SET_NULL, related_name='quote_blocks')
    position = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['group__position', 'position', 'title']
        constraints = [models.UniqueConstraint(fields=['group', 'title'], name='unique_block_title_in_group')]

    def __str__(self):
        return f'{self.group} · {self.title}'


class QuoteBlockLine(PriceLine):
    block = models.ForeignKey(QuoteBlock, on_delete=models.CASCADE, related_name='lines')

    class Meta(PriceLine.Meta):
        pass


class QuoteSettings(models.Model):
    """One row: what every new quotation copies that isn't a block. Not the issuer, which is
    typed in each quotation (decided 2026-12-21)."""

    tax_note = text_field(MAX_DETAIL)
    validity_days = models.PositiveSmallIntegerField(default=30)
    payment_terms = text_field(MAX_DETAIL)

    @classmethod
    def load(cls):
        return cls.objects.get_or_create(pk=1)[0]


class QuoteNumber(models.Model):
    """The last number given in a year. Numbers are Q-<year>-<NNN> and never reused, not even
    after a quotation is deleted: a number a client has seen always means one quotation."""

    year = models.PositiveSmallIntegerField(unique=True)
    last = models.PositiveIntegerField(default=0)


class Quote(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        SENT = 'sent', 'Sent'
        ACCEPTED = 'accepted', 'Accepted'
        DECLINED = 'declined', 'Declined'

    number = models.CharField(max_length=20, unique=True)
    date = models.DateField()
    # The billing text below is what the document prints, so deleting the client keeps the quotation.
    client = models.ForeignKey(Client, null=True, blank=True, on_delete=models.SET_NULL, related_name='quotes')
    billing = text_field(MAX_DETAIL)
    title = models.CharField(max_length=150, validators=[no_secrets])
    intro = text_field()
    issuer = text_field(MAX_DETAIL)
    # Copied from QuoteSettings when the quotation is made, so changing them never rewrites one sent.
    validity_days = models.PositiveSmallIntegerField(default=30)
    payment_terms = text_field(MAX_DETAIL)
    tax_note = text_field(MAX_DETAIL)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date', '-number']

    def __str__(self):
        return f'{self.number} {self.title}'


class QuoteItem(models.Model):
    """One block in one quotation, copied: its text is the quotation's own from then on."""

    class State(models.TextChoices):
        INCLUDED = 'included', 'Included'           # in the text, its lines counted
        OPTIONAL = 'optional', 'Optional'           # in the text, its lines shown but never counted
        DECLINED = 'declined', 'Declined'           # in the text with its "not requested" line
        LEFT_OUT = 'left_out', 'Left out'           # not in the document; kept so its edits aren't lost

    quote = models.ForeignKey(Quote, on_delete=models.CASCADE, related_name='items')
    # Only to copy it again ("update from the library"); the item doesn't need it.
    block = models.ForeignKey(QuoteBlock, null=True, blank=True, on_delete=models.SET_NULL, related_name='quote_items')
    group_name = models.CharField(max_length=80)
    price_heading = models.CharField(max_length=80, blank=True, validators=[no_secrets])
    title = models.CharField(max_length=120, validators=[no_secrets])
    body = text_field()
    detail_included = text_field(MAX_DETAIL)
    detail_declined = text_field(MAX_DETAIL)
    state = models.CharField(max_length=10, choices=State.choices, default=State.INCLUDED)
    # The library's order when it was copied: the group's position, then the block's.
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['position', 'id']
        constraints = [models.UniqueConstraint(fields=['quote', 'block'], condition=Q(block__isnull=False),
                                               name='one_item_per_block_in_quote')]

    def __str__(self):
        return f'{self.quote.number} · {self.title}'

    @property
    def detail(self):
        if self.state == self.State.DECLINED:
            return self.detail_declined
        if self.state == self.State.LEFT_OUT:
            return ''
        return self.detail_included


class QuoteLine(PriceLine):
    item = models.ForeignKey(QuoteItem, on_delete=models.CASCADE, related_name='lines')

    class Meta(PriceLine.Meta):
        pass


def shown_lines(item, lines=None):
    """The price lines an item shows in the document, by its state."""
    lines = item.lines.all() if lines is None else lines
    if item.state in (QuoteItem.State.INCLUDED, QuoteItem.State.OPTIONAL):
        return [line for line in lines if line.when in (When.INCLUDED, When.BOTH)]
    if item.state == QuoteItem.State.DECLINED:
        return [line for line in lines if line.when in (When.DECLINED, When.BOTH)]
    return []


def totals(items):
    """The sums of the shown lines by unit, counted and optional. TOTALE is the one-off lines plus
    the first year of the yearly ones; monthly lines are listed, never added (decided 2026-12-21)."""
    sums = {kind: {unit: Decimal('0') for unit in Unit.values} for kind in ('counted', 'optional')}
    for item in items:
        kind = 'optional' if item.state == QuoteItem.State.OPTIONAL else 'counted'
        for line in shown_lines(item):
            sums[kind][line.unit] += line.amount
    for part in sums.values():
        part['total'] = part[Unit.ONCE] + part[Unit.YEAR]
    return sums
