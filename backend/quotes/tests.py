"""Quotes: the library, quotations made from it, their numbers and totals (on the demo seed)."""
import datetime

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from catalog.models import Client
from . import compose
from .models import Quote, QuoteBlock, QuoteGroup, QuoteItem, QuoteSettings

# Built from parts, so the public repository trips no secret scanner.
FAKE_GITHUB_TOKEN = 'gh' + 'p_' + 'a1B2c3D4e5' * 4


class QuoteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('import_inventory', verbosity=0)

    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create(username='me'))
        self.bakery = Client.objects.get(name='Northwind Bakery')

    def make(self, **kw):
        body = {'client': self.bakery.id, 'title': 'New shop', 'date': '2026-05-04', **kw}
        response = self.api.post('/api/quotes/', body, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def block(self, title):
        return QuoteBlock.objects.get(title=title)

    def test_numbers_run_per_year_and_are_never_reused(self):
        first = self.make()                                 # the seed's quotation is Q-2026-001
        self.assertEqual(first['number'], 'Q-2026-002')
        self.api.delete(f'/api/quotes/{first["number"]}/')
        self.assertEqual(self.make()['number'], 'Q-2026-003')
        self.assertEqual(self.make(date='2027-01-10')['number'], 'Q-2027-001')

    def test_a_new_quotation_copies_the_client_the_settings_and_the_always_blocks(self):
        QuoteSettings.objects.filter(pk=1).update(validity_days=15)
        quote = self.make()
        self.assertTrue(quote['billing'].startswith('**Northwind Bakery Ltd**'))
        self.assertEqual(quote['validity_days'], 15)
        self.assertEqual(quote['status'], 'draft')
        always = set(QuoteBlock.objects.filter(always=True).values_list('title', flat=True))
        self.assertEqual({i['title'] for i in quote['items']}, always)
        # A field sent wins over the default.
        self.assertEqual(self.make(validity_days=60, billing='Someone else')['billing'], 'Someone else')

    def test_a_block_is_copied_with_its_placeholders_filled(self):
        quote = self.make(title='Bakery shop')
        design = next(i for i in quote['items'] if i['title'] == 'Design')
        self.assertIn('for Northwind Bakery,', design['body'])
        development = next(i for i in quote['items'] if i['title'] == 'Development')
        self.assertIn('around Bakery shop:', development['body'])
        self.assertNotIn('{', development['body'])

    def test_editing_the_library_never_changes_a_quotation_until_it_is_refreshed(self):
        quote = self.make()
        hosting = self.block('Hosting')
        added = self.api.post('/api/quote-items/', {'quote': quote['number'], 'block': hosting.id, 'state': 'included'},
                              format='json').json()
        self.assertEqual(added['group_name'], 'Technical infrastructure')
        self.api.patch(f'/api/quote-blocks/{hosting.id}/', {'body': 'New text.', 'lines': [
            {'label': 'Hosting', 'amount': '200.00', 'unit': 'year'}]}, format='json')
        item = self.api.get(f'/api/quote-items/{added["id"]}/').json()
        self.assertNotEqual(item['body'], 'New text.')
        self.assertEqual(item['lines'][0]['amount'], '120.00')
        refreshed = self.api.post(f'/api/quote-items/{added["id"]}/refresh/').json()
        self.assertEqual((refreshed['body'], refreshed['state']), ('New text.', 'included'))
        self.assertEqual([line['amount'] for line in refreshed['lines']], ['200.00'])

    def test_one_item_per_block(self):
        quote = self.make()
        design = self.block('Design')
        response = self.api.post('/api/quote-items/', {'quote': quote['number'], 'block': design.id}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('already', response.json()['block'][0])

    def test_the_total_is_one_off_plus_the_first_year_and_optional_sections_stay_apart(self):
        # The seed's quotation: 480 + 1500 + 160 one-off, 120 + 50 a year, the domain declined
        # (its €0 line), two optional sections.
        quote = self.api.get('/api/quotes/Q-2026-001/').json()
        self.assertEqual(quote['totals']['counted'], {'once': '2140.00', 'year': '170.00', 'month': '0.00', 'total': '2310.00'})
        self.assertEqual(quote['totals']['optional'], {'once': '250.00', 'year': '0.00', 'month': '30.00', 'total': '250.00'})
        domain = next(i for i in quote['items'] if i['title'] == 'Domain')
        self.assertEqual((domain['detail'], [line['detail'] for line in domain['shown_lines']]),
                         ('No domain was requested.', ['No domain.']))
        # Left out: out of the document and the totals, its edits kept.
        hosting = next(i for i in quote['items'] if i['title'] == 'Hosting')
        self.api.patch(f'/api/quote-items/{hosting["id"]}/', {'state': 'left_out'}, format='json')
        after = self.api.get('/api/quotes/Q-2026-001/').json()
        self.assertEqual(after['totals']['counted']['total'], '2190.00')
        self.assertEqual(next(i for i in after['items'] if i['title'] == 'Hosting')['shown_lines'], [])
        listed = self.api.get('/api/quotes/').json()
        self.assertEqual(listed[0]['totals']['counted']['total'], '2190.00')
        self.assertNotIn('items', listed[0])

    def test_an_item_stays_in_its_quotation(self):
        quote = self.make()
        item = quote['items'][0]
        response = self.api.patch(f'/api/quote-items/{item["id"]}/', {'quote': 'Q-2026-001'}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_library_rules(self):
        group = QuoteGroup.objects.get(name='Support')
        response = self.api.delete(f'/api/quote-groups/{group.id}/')
        self.assertEqual(response.status_code, 400)
        self.assertIn('3 blocks are in Support', response.json()['detail'])
        same = self.api.post('/api/quote-blocks/', {'group': group.id, 'title': 'basic support'}, format='json')
        self.assertEqual(same.status_code, 400)
        secret = self.api.post('/api/quote-blocks/', {'group': group.id, 'title': 'Keys', 'body': FAKE_GITHUB_TOKEN},
                               format='json')
        self.assertEqual(secret.status_code, 400)
        new = self.api.post('/api/quote-blocks/', {'group': group.id, 'title': 'Training', 'lines': [
            {'label': 'One session', 'amount': '90'}, {'label': 'Discount', 'amount': '-10'}]}, format='json').json()
        self.assertEqual((new['position'], [line['amount'] for line in new['lines']]), (4, ['90.00', '-10.00']))

    def test_reordering_the_library(self):
        ids = list(QuoteGroup.objects.values_list('id', flat=True))
        moved = self.api.post('/api/quote-groups/reorder/', {'ids': ids[::-1]}, format='json').json()
        self.assertEqual([g['id'] for g in moved], ids[::-1])
        self.assertEqual(self.api.post('/api/quote-groups/reorder/', {'ids': ids[:1]}, format='json').status_code, 400)

    def test_drafts_follow_the_library_order(self):
        draft = Quote.objects.get(number=self.make()['number'])     # the always blocks, in three groups
        sent = Quote.objects.get(number='Q-2026-001')               # the seed's, sent
        titles = lambda quote: list(quote.items.values_list('title', flat=True))
        sent_before = titles(sent)
        groups = list(QuoteGroup.objects.values_list('id', flat=True))
        self.api.post('/api/quote-groups/reorder/', {'ids': groups[::-1]}, format='json')
        self.assertEqual(titles(draft), ['Credits', 'Basic support', 'Design', 'Development', 'Testing'])
        work = list(QuoteBlock.objects.filter(group__name='How we work').values_list('id', flat=True))
        rest = list(QuoteBlock.objects.exclude(group__name='How we work').values_list('id', flat=True))
        self.api.post('/api/quote-blocks/reorder/', {'ids': work[::-1] + rest}, format='json')
        self.assertEqual(titles(draft)[2:], ['Testing', 'Development', 'Design'])
        self.assertEqual(titles(sent), sent_before)

    def test_the_number_can_be_changed_by_hand(self):
        number = self.make()['number']                                       # Q-2026-002
        changed = self.api.patch(f'/api/quotes/{number}/', {'number': 'Q-2026-010'}, format='json')
        self.assertEqual((changed.status_code, changed.json()['number']), (200, 'Q-2026-010'))
        self.assertEqual(self.make()['number'], 'Q-2026-011')               # the counter moved past it
        lower = self.api.patch('/api/quotes/Q-2026-010/', {'number': 'Q-2026-005'}, format='json')
        self.assertEqual(lower.status_code, 200)
        self.assertEqual(self.make()['number'], 'Q-2026-012')               # ...and never back
        for taken in ('Q-2026-001', 'Q-2026-1', 'q-2026-006', 'Q/2026/005', ''):   # the seed's; too short; not the form
            self.assertEqual(self.api.patch('/api/quotes/Q-2026-005/', {'number': taken}, format='json').status_code,
                             400, taken)
        made = self.make(number='Q-2026-900')                                # a new one gets the next number anyway
        self.assertEqual(made['number'], 'Q-2026-013')

    def test_settings_are_one_row(self):
        self.api.patch('/api/quote-settings/', {'validity_days': 45}, format='json')
        self.assertEqual(self.api.get('/api/quote-settings/').json()['validity_days'], 45)
        self.assertEqual(QuoteSettings.objects.count(), 1)

    def test_deleting_the_client_keeps_the_quotation(self):
        quote = Quote.objects.get(number='Q-2026-001')
        self.bakery.delete()
        quote.refresh_from_db()
        self.assertIsNone(quote.client)
        self.assertTrue(quote.billing.startswith('**Northwind Bakery Ltd**'))

    def test_compose_fills_the_date(self):
        quote = compose.new_quote(title='T', date=datetime.date(2026, 7, 9), client=self.bakery)
        block = QuoteBlock.objects.create(group=QuoteGroup.objects.first(), title='Dated', body='Valid from {date}.')
        self.assertEqual(compose.add_block(quote, block, QuoteItem.State.INCLUDED).body, 'Valid from 09/07/2026.')

    def test_client_billing_through_the_api(self):
        self.api.patch(f'/api/clients/{self.bakery.id}/', {'billing': 'Bakery Ltd'}, format='json')
        self.assertEqual(self.api.get(f'/api/clients/{self.bakery.id}/').json()['billing'], 'Bakery Ltd')
