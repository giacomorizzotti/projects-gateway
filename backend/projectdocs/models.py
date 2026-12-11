"""Docs: Markdown documents that belong to a project (a runbook, the architecture, decisions, a
client's requirements…) or to a platform (how the server is set up, what its cron runs, how to
restore it), longer than their notes should hold. Edited in the web app, uploaded as .md files,
and read and written by Claude through the connector (get_project_doc, set_project_doc), every
write logged with the text before and after. Never secrets: the same check as the coding
standards."""
from django.core.validators import MaxLengthValidator
from django.db import models
from django.db.models import Q

from catalog.models import Platform, Project
from standards.models import no_secrets

MAX_BODY = 200_000          # characters: a long runbook is a few thousand


class Doc(models.Model):
    # Exactly one of the two: the doc's owner.
    project = models.ForeignKey(Project, null=True, blank=True, on_delete=models.CASCADE, related_name='docs')
    platform = models.ForeignKey(Platform, null=True, blank=True, on_delete=models.CASCADE, related_name='docs')
    title = models.CharField(max_length=120, validators=[no_secrets])
    # From the first title, then kept: the doc page's address doesn't change with a rename.
    slug = models.SlugField(max_length=120)
    body = models.TextField(blank=True, validators=[no_secrets, MaxLengthValidator(MAX_BODY)])
    position = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['position', 'title']
        constraints = [
            models.CheckConstraint(
                condition=Q(project__isnull=False, platform__isnull=True) | Q(project__isnull=True, platform__isnull=False),
                name='doc_has_one_owner'),
            # A NULL owner never clashes, so each pair only binds its own kind of doc.
            models.UniqueConstraint(fields=['project', 'slug'], name='unique_doc_slug_in_project'),
            models.UniqueConstraint(fields=['project', 'title'], name='unique_doc_title_in_project'),
            models.UniqueConstraint(fields=['platform', 'slug'], name='unique_doc_slug_on_platform'),
            models.UniqueConstraint(fields=['platform', 'title'], name='unique_doc_title_on_platform'),
        ]

    def __str__(self):
        return f'{self.owner} · {self.title}'

    @property
    def owner(self):
        return self.project if self.project_id else self.platform

    @property
    def name(self):                 # for the connector's name lookups
        return self.title
