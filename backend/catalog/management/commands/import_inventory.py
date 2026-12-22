"""Load an inventory (a YAML file in seed/demo.yaml's format) into the catalog.

    manage.py import_inventory [path]        # default: seed/demo.yaml, the invented demo

Meant to run ONCE, on an empty catalog: after that the gateway's database is the source of
truth. With --force it updates an existing catalog instead. Seeded objects get their fields
updated, and seeded projects/platforms get their environments, links and dependencies
REPLACED, so edits made in the gateway to those would be lost.
"""
from decimal import Decimal
from pathlib import Path

import yaml
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.text import slugify

from catalog.models import (Client, Dependency, Environment, Link, Platform, Project, Repository,
                            Service, Technology)
from quotes import compose
from quotes.models import Quote, QuoteBlock, QuoteBlockLine, QuoteGroup, QuoteSettings
from standards.models import Standard

PLATFORM_FIELDS = ['name', 'kind', 'provider', 'location', 'public_ips', 'dynamic_dns', 'hostnames',
                   'os', 'notes', 'cleanup_notes']
REPOSITORY_FIELDS = ['name', 'status', 'hosting', 'remote_url', 'local_path', 'private', 'notes']
PROJECT_FIELDS = ['name', 'group', 'status', 'description', 'notes']
ENVIRONMENT_FIELDS = ['name', 'kind', 'urls', 'runtime', 'path', 'branch', 'deploy', 'notes']


class Command(BaseCommand):
    help = 'Load an inventory (YAML, seed/demo.yaml by default) into an empty catalog.'

    def add_arguments(self, parser):
        parser.add_argument('path', nargs='?', default=str(settings.REPO_DIR / 'seed' / 'demo.yaml'))
        parser.add_argument('--force', action='store_true',
                            help='Update a catalog that already has projects (see the module docstring).')

    def handle(self, path, force, **options):
        if Project.objects.exists() and not force:
            raise CommandError('The catalog already has projects. Use --force to update it from the '
                               'seed (seeded environments, links and dependencies get replaced).')
        data = yaml.safe_load(Path(path).read_text())
        try:
            with transaction.atomic():
                counts = self.load(data)
        except ValidationError as e:
            raise CommandError(f'Invalid data: {e}')
        if options['verbosity'] > 0:
            self.stdout.write(self.style.SUCCESS(
                'Imported: ' + ', '.join(f'{n} {what}' for what, n in counts.items())))

    # -- helpers ------------------------------------------------------------------------------

    def save(self, model, lookup, values):
        obj = model.objects.filter(**lookup).first() or model(**lookup)
        for field, value in values.items():
            setattr(obj, field, value)
        try:
            obj.full_clean()
        except ValidationError as e:
            raise ValidationError(f'{model.__name__} {lookup}: {e.message_dict}')
        obj.save()
        return obj

    @staticmethod
    def pick(item, fields):
        return {f: item[f] for f in fields if f in item and item[f] is not None}

    @staticmethod
    def get(mapping, key, what, where):
        if key not in mapping:
            raise CommandError(f'{where}: unknown {what} "{key}"')
        return mapping[key]

    # -- import -------------------------------------------------------------------------------

    def load(self, data):
        techs = {}
        for t in data.get('technologies', []):
            techs[t['name']] = self.save(Technology, {'name': t['name']},
                                         {'category': t.get('category', 'other')})

        clients = {}
        for c in data.get('clients', []):
            # A name, or {name, billing}: the billing details its quotations copy.
            name = c if isinstance(c, str) else c['name']
            values = {'slug': slugify(name)}
            if isinstance(c, dict) and 'billing' in c:
                values['billing'] = c['billing']
            clients[name] = self.save(Client, {'name': name}, values)

        platforms = {}
        for p in data.get('platforms', []):
            platform = self.save(Platform, {'slug': p['slug']}, self.pick(p, PLATFORM_FIELDS))
            platform.links.all().delete()
            for i, link in enumerate(p.get('links', [])):
                self.save(Link, {'platform': platform, 'label': link['label']},
                          {'url': link['url'], 'position': i})
            platforms[p['slug']] = platform

        repos = {}
        for r in data.get('repositories', []):
            repos[r['slug']] = self.save(Repository, {'slug': r['slug']}, self.pick(r, REPOSITORY_FIELDS))

        projects = {}
        for p in data.get('projects', []):
            where = f'project {p["slug"]}'
            values = self.pick(p, PROJECT_FIELDS)
            values['client'] = self.get(clients, p['client'], 'client', where) if p.get('client') else None
            project = self.save(Project, {'slug': p['slug']}, values)
            project.technologies.set([self.get(techs, t, 'technology', where) for t in p.get('technologies', [])])
            for slug in p.get('repositories', []):
                self.get(repos, slug, 'repository', where).projects.add(project)

            project.environments.all().delete()
            for i, env in enumerate(p.get('environments', [])):
                for url in env.get('urls', []):
                    if not url.startswith(('https://', 'http://')):
                        raise CommandError(f'{where}: "{url}" is not an http(s) URL')
                values = self.pick(env, ENVIRONMENT_FIELDS)
                values['platform'] = (self.get(platforms, env['platform'], 'platform', where)
                                      if env.get('platform') else None)
                values['checks_enabled'] = env.get('checks', True)
                values['planned'] = env.get('planned', False)
                values['position'] = i
                self.save(Environment, {'project': project, 'name': env['name']}, values)
            projects[p['slug']] = project

        # Dependencies last: they point at projects that may come later in the file.
        Dependency.objects.filter(project__in=projects.values()).delete()
        dependency_count = 0
        for p in data.get('projects', []):
            for dep in p.get('depends_on', []):
                where = f'project {p["slug"]} depends_on'
                source, target = projects[p['slug']], self.get(projects, dep['project'], 'project', where)
                environment = None
                if dep.get('environment'):
                    environment = source.environments.filter(name=dep['environment']).first()
                    if environment is None:
                        raise CommandError(f'{where}: unknown environment "{dep["environment"]}"')
                self.save(Dependency, {'project': source, 'depends_on': target, 'environment': environment},
                          {'kind': dep.get('kind', 'other'), 'via': dep.get('via', ''),
                           'version': str(dep.get('version', '')), 'reference': dep.get('reference', ''),
                           'notes': dep.get('notes', '')})
                dependency_count += 1

        services = {}
        for sv in data.get('services', []):
            service = self.save(Service, {'slug': sv['slug']}, self.pick(sv, ['name', 'kind', 'url', 'account', 'notes']))
            service.projects.set([self.get(projects, slug, 'project', f'service {sv["slug"]}')
                                  for slug in sv.get('projects', [])])
            services[sv['slug']] = service

        # The coding standards: technologies and clients by name, the rest by slug.
        standards = []
        for i, st in enumerate(data.get('standards', []), 1):
            where = f'standard {st["title"]}'
            standard = self.save(Standard, {'slug': st.get('slug') or slugify(st['title'])}, {
                'title': st['title'], 'summary': st['summary'], 'body': st['body'],
                'for_every_project': st.get('for_every_project', True), 'position': i})
            standard.technologies.set([self.get(techs, n, 'technology', where) for n in st.get('technologies', [])])
            standard.clients.set([self.get(clients, n, 'client', where) for n in st.get('clients', [])])
            standard.platforms.set([self.get(platforms, n, 'platform', where) for n in st.get('platforms', [])])
            standard.services.set([self.get(services, n, 'service', where) for n in st.get('services', [])])
            standard.projects.set([self.get(projects, n, 'project', where) for n in st.get('projects', [])])
            standards.append(standard)

        quote_blocks, quotes = self.load_quotes(data, clients, services)

        return {
            'platforms': len(platforms), 'clients': len(clients), 'technologies': len(techs),
            'repositories': len(repos), 'projects': len(projects),
            'environments': Environment.objects.filter(project__in=projects.values()).count(),
            'dependencies': dependency_count, 'services': len(services), 'standards': len(standards),
            'quote blocks': quote_blocks, 'quotes': quotes,
        }

    def load_quotes(self, data, clients, services):
        """The quotations' settings and library (groups, blocks and their lines), then quotations
        made from them the way the app makes them (quotes/compose.py). A quotation already there
        (by title) is left alone: its number was given once."""
        if 'quote_settings' in data:
            row = QuoteSettings.load()
            for field, value in self.pick(data['quote_settings'], ['tax_note', 'validity_days', 'payment_terms']).items():
                setattr(row, field, value)
            row.full_clean()
            row.save()

        blocks = {}
        for gi, g in enumerate(data.get('quote_groups', []), 1):
            group = self.save(QuoteGroup, {'name': g['name']}, {'position': gi})
            for bi, b in enumerate(g.get('blocks', []), 1):
                where = f'quote block {g["name"]} / {b["title"]}'
                values = self.pick(b, ['body', 'always', 'detail_included', 'detail_declined', 'price_heading'])
                values['position'] = bi
                values['service'] = self.get(services, b['service'], 'service', where) if b.get('service') else None
                block = self.save(QuoteBlock, {'group': group, 'title': b['title']}, values)
                block.lines.all().delete()
                for li, line in enumerate(b.get('lines', []), 1):
                    values = self.pick(line, ['label', 'detail', 'hours', 'unit', 'when'])
                    values['amount'] = Decimal(str(line.get('amount', 0)))
                    self.save(QuoteBlockLine, {'block': block, 'position': li}, values)
                blocks[f'{g["name"]} / {b["title"]}'] = block

        made = 0
        for q in data.get('quotes', []):
            if Quote.objects.filter(title=q['title']).exists():
                continue
            where = f'quote {q["title"]}'
            client = self.get(clients, q['client'], 'client', where) if q.get('client') else None
            quote = compose.new_quote(title=q['title'], date=q['date'], client=client,
                                      **self.pick(q, ['intro', 'issuer', 'status']))
            for it in q.get('items', []):
                block = self.get(blocks, it['block'], 'quote block', where)
                item = quote.items.filter(block=block).first()
                if item:
                    item.state = it['state']
                    item.save(update_fields=['state'])
                else:
                    compose.add_block(quote, block, it['state'])
            made += 1
        return len(blocks), made
