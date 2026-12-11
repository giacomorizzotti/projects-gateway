"""Project docs: Markdown documents that belong to a project (a runbook, the architecture,
decisions, a client's requirements…), longer than its notes should hold. Edited in the web app,
uploaded as .md files, and read and written by Claude through the connector (get_project_doc,
set_project_doc), every write logged with the text before and after. Never secrets: the same
check as the coding standards."""
from django.core.validators import MaxLengthValidator
from django.db import models

from catalog.models import Project
from standards.models import no_secrets

MAX_BODY = 200_000          # characters: a long runbook is a few thousand


class ProjectDoc(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='docs')
    title = models.CharField(max_length=120, validators=[no_secrets])
    # From the first title, then kept: the doc page's address doesn't change with a rename.
    slug = models.SlugField(max_length=120)
    body = models.TextField(blank=True, validators=[no_secrets, MaxLengthValidator(MAX_BODY)])
    position = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['position', 'title']
        constraints = [
            models.UniqueConstraint(fields=['project', 'slug'], name='unique_doc_slug_in_project'),
            models.UniqueConstraint(fields=['project', 'title'], name='unique_doc_title_in_project'),
        ]

    def __str__(self):
        return f'{self.project} · {self.title}'

    @property
    def name(self):                 # for the connector's name lookups
        return self.title
