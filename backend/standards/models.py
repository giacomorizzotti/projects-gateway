"""The coding standards: how code is written, secured, tested, documented and deployed in every
project, for the people and the Claude sessions working on them.

Sections of Markdown, each for every project or only for the projects using some technologies.
Claude reads them through the connector's get_standards. Only the web app edits them, never the
connector: they're instructions to every Claude session, so a session must not be able to
rewrite what the next one is told.
"""
import re

from django.core.exceptions import ValidationError
from django.db import models

# What a secret looks like, by the formats that can't be anything else. The standards go to
# every Claude session that asks: a pasted key would go with them. Built from parts, so this
# file doesn't trip a secret scanner itself.
SECRET_FORMATS = [
    (re.compile('-----BEGIN [A-Z0-9 ]*PRIVATE ' + r'KEY'), 'a private key'),
    (re.compile(r'\bgh[pousr]_[A-Za-z0-9]{30,}'), 'a GitHub token'),
    (re.compile(r'\bgithub_pat_[A-Za-z0-9_]{30,}'), 'a GitHub token'),
    (re.compile(r'\bsk-ant-[A-Za-z0-9_-]{20,}'), 'an Anthropic API key'),
    (re.compile(r'\bsk-(?:proj-)?[A-Za-z0-9_-]{30,}'), 'an API key'),
    (re.compile(r'\bxox[abposr]-[A-Za-z0-9-]{10,}'), 'a Slack token'),
    (re.compile(r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b'), 'an AWS access key'),
    (re.compile(r'\b\d{8,10}:AA[A-Za-z0-9_-]{33}\b'), 'a Telegram bot token'),
    (re.compile(r'\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}'), 'a signed token (JWT)'),
]

FENCE = re.compile(r'^ {0,3}(```|~~~)')
TOP_HEADING = re.compile(r'^ {0,3}#{1,2}(\s|$)')


def no_secrets(text):
    for pattern, what in SECRET_FORMATS:
        if pattern.search(text or ''):
            raise ValidationError(f'This looks like {what}. No secrets here: say where it lives instead.')


def no_top_headings(text):
    """Headings inside a section start at ###: Claude reads each section under its title as a ##
    heading, so a # or ## inside would read as the start of another section."""
    fenced = False
    for line in (text or '').splitlines():
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and TOP_HEADING.match(line):
            raise ValidationError(f'Start headings at ### here: the section’s title is the ## above them '
                                  f'(“{line.strip()[:60]}”).')


class Standard(models.Model):
    """One section of the standards: Security, Python and Django, Deploying on the home server…

    It may link catalog objects: the technologies, platforms, services, clients and projects it's
    about. Unless it's for every project, those links decide which projects it's for: a project
    using one of the technologies or services, with an environment on one of the platforms, of
    one of the clients, or one of the projects. "Every project" is a field of its own, not "no
    links": deleting the one platform a section links leaves it for no project, rather than
    suddenly for all of them.
    """

    title = models.CharField(max_length=100, unique=True, validators=[no_secrets])
    # Made from the first title, then kept: get_standards(section=…) takes it, as it takes the title.
    slug = models.SlugField(max_length=100, unique=True)
    # One line: what it covers. get_standards' list of sections shows it, so Claude can pick.
    summary = models.CharField(max_length=255, validators=[no_secrets])
    body = models.TextField(validators=[no_secrets, no_top_headings])   # Markdown
    for_every_project = models.BooleanField(default=True)
    technologies = models.ManyToManyField('catalog.Technology', blank=True, related_name='standards')
    platforms = models.ManyToManyField('catalog.Platform', blank=True, related_name='standards')
    services = models.ManyToManyField('catalog.Service', blank=True, related_name='standards')
    clients = models.ManyToManyField('catalog.Client', blank=True, related_name='standards')
    projects = models.ManyToManyField('catalog.Project', blank=True, related_name='standards')
    position = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    LINKS = ['technologies', 'platforms', 'services', 'clients', 'projects']

    class Meta:
        ordering = ['position', 'title']

    def __str__(self):
        return self.title

    @property
    def name(self):
        # The connector finds things by slug or name (connector.names.pick).
        return self.title

    def is_for(self, facts):
        """Whether this section is for a project, given its `ProjectFacts`."""
        if self.for_every_project:
            return True
        return any({o.pk for o in getattr(self, link).all()} & getattr(facts, link) for link in self.LINKS)


class ProjectFacts:
    """What decides which sections a project gets: the ids of its technologies, services,
    platforms (through its environments), client, and itself. Or, for a project not in the
    catalog yet, only technologies."""

    def __init__(self, project=None, technologies=()):
        self.technologies = {t.pk for t in technologies}
        self.platforms, self.services, self.clients, self.projects = set(), set(), set(), set()
        if project is not None:
            self.technologies |= set(project.technologies.values_list('pk', flat=True))
            self.platforms = set(project.environments.exclude(platform=None).values_list('platform_id', flat=True))
            self.services = set(project.services.values_list('pk', flat=True))
            self.clients = {project.client_id} if project.client_id else set()
            self.projects = {project.pk}


def sections_for(facts):
    """The sections for a project, in order, and the others."""
    every = Standard.objects.prefetch_related(*Standard.LINKS)
    mine, others = [], []
    for s in every:
        (mine if s.is_for(facts) else others).append(s)
    return mine, others
