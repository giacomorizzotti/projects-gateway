"""Making quotations: a number, the settings' defaults and the always-included blocks for a new
one; a block copied into one, its placeholders filled. The API, the demo seed and the tests all
go through here, so a quotation is made the same way everywhere."""
import re

from django.db import transaction

from .models import Quote, QuoteBlock, QuoteItem, QuoteLine, QuoteNumber, QuoteSettings

LINE_FIELDS = ['label', 'detail', 'hours', 'amount', 'unit', 'when', 'position']


def next_number(year):
    """Q-<year>-<NNN>: the year's next number, never one given before (QuoteNumber)."""
    with transaction.atomic():
        counter, _ = QuoteNumber.objects.select_for_update().get_or_create(year=year)
        counter.last += 1
        counter.save(update_fields=['last'])
    return f'Q-{year}-{counter.last:03d}'


# The form every number has: the API's and the pages' routes match it, and string order sorts it.
NUMBER = re.compile(r'Q-(\d{4})-(\d{3,})')


def claim_number(number):
    """A number typed by hand: the year's counter moves up to it, so next_number never gives it
    again. It never moves down: a number given once, even to a quotation since deleted, stays used."""
    year, n = (int(part) for part in NUMBER.fullmatch(number).groups())
    with transaction.atomic():
        counter, _ = QuoteNumber.objects.select_for_update().get_or_create(year=year)
        if n > counter.last:
            counter.last = n
            counter.save(update_fields=['last'])


def fill(text, quote):
    """{client}, {project} and {date} → this quotation's: a block can't carry another client's name."""
    if not text or '{' not in text:
        return text
    values = {
        '{client}': quote.client.name if quote.client_id else '',
        '{project}': quote.title,
        '{date}': quote.date.strftime('%d/%m/%Y'),
    }
    for placeholder, value in values.items():
        text = text.replace(placeholder, value)
    return text


@transaction.atomic
def new_quote(*, title, date, client=None, **fields):
    """A draft with the next number, the client's billing details and the settings' defaults
    (each overridable by `fields`), and every `always` block included."""
    settings = QuoteSettings.load()
    defaults = {
        'billing': client.billing if client else '',
        'validity_days': settings.validity_days,
        'payment_terms': settings.payment_terms,
        'tax_note': settings.tax_note,
    }
    quote = Quote.objects.create(number=next_number(date.year), title=title, date=date, client=client,
                                 **{**defaults, **fields})
    for block in QuoteBlock.objects.filter(always=True).select_related('group'):
        add_block(quote, block, QuoteItem.State.INCLUDED)
    return quote


def place(block):
    """A block's place in a quotation: its group's position, then its own."""
    return block.group.position * 1000 + block.position


def follow_library():
    """Draft quotations take the library's current order, after a reorder: each item copied from a
    block still in the library gets that block's place again. Sent, accepted and declined ones keep
    the order they went out with."""
    items = QuoteItem.objects.filter(quote__status=Quote.Status.DRAFT, block__isnull=False).select_related('block__group')
    moved = []
    for item in items:
        if item.position != place(item.block):
            item.position = place(item.block)
            moved.append(item)
    QuoteItem.objects.bulk_update(moved, ['position'])


def _copy(item, block, quote):
    item.group_name = block.group.name
    item.price_heading = fill(block.price_heading, quote)
    item.title = fill(block.title, quote)
    item.body = fill(block.body, quote)
    item.detail_included = fill(block.detail_included, quote)
    item.detail_declined = fill(block.detail_declined, quote)
    item.position = place(block)
    item.save()
    item.lines.all().delete()
    QuoteLine.objects.bulk_create([_line(item, line, quote) for line in block.lines.all()])
    return item


def _line(item, line, quote):
    values = {f: getattr(line, f) for f in LINE_FIELDS}
    values['label'] = fill(values['label'], quote)
    values['detail'] = fill(values['detail'], quote)
    return QuoteLine(item=item, **values)


@transaction.atomic
def add_block(quote, block, state=QuoteItem.State.INCLUDED):
    """The block copied into the quotation, text and lines."""
    return _copy(QuoteItem(quote=quote, block=block, state=state), block, quote)


@transaction.atomic
def refresh_item(item):
    """The item copied again from its block ("update from the library"), keeping its state. Its
    own edits are replaced."""
    return _copy(item, item.block, item.quote)
