"""The standards as Claude reads them (the connector's get_standards) and as the Standards page
copies them: Markdown, each section under its title as a ## heading, then a line saying which
projects it's for. Plain text rather than JSON, so Claude reads a document, not escaped strings.
"""
from django.utils import timezone

from .models import ProjectFacts, Standard, sections_for

NONE_YET = 'No coding standards yet: the user writes them on the gateway’s Standards page.'

LINK_WORDS = [('technologies', 'technology', 'technologies'), ('platforms', 'platform', 'platforms'),
              ('services', 'service', 'services'), ('clients', 'client', 'clients'),
              ('projects', 'project', 'projects')]


def links_text(s):
    """What a section links, e.g. "technologies Django, Python; platform Home server"."""
    parts = []
    for link, one, many in LINK_WORDS:
        names = [o.name for o in getattr(s, link).all()]
        if names:
            parts.append(f'{one if len(names) == 1 else many} {", ".join(names)}')
    return '; '.join(parts)


def scope_text(s):
    links = links_text(s)
    if s.for_every_project:
        return 'For every project' + (f'; about {links}' if links else '')
    return f'Only for projects with {links}' if links else 'For no project: it links nothing'


def section(s):
    when = timezone.localtime(s.updated_at).date().isoformat()
    return f'## {s.title}\n\n_{scope_text(s)}. Updated {when}._\n\n{s.body.strip()}'


def _all():
    return list(Standard.objects.prefetch_related(*Standard.LINKS))


def index():
    sections = _all()
    if not sections:
        return NONE_YET
    lines = ['# Coding standards', '',
             f'The user’s own rules for their projects, in {len(sections)} sections. Read the ones for the '
             'project you’re working on: get_standards with `project`, or with `technologies` for a project '
             'not in the catalog yet. `section` gives one section in full.', '']
    lines += [f'- **{s.title}** (`{s.slug}`): {s.summary} _{scope_text(s)}._' for s in sections]
    return '\n'.join(lines)


def everything():
    sections = _all()
    if not sections:
        return NONE_YET
    return '\n\n'.join(['# Coding standards'] + [section(s) for s in sections]) + '\n'


def for_project(project=None, technologies=(), unknown=()):
    """The sections for a project in the catalog, or for one not there yet that uses these
    `technologies` (and `unknown`: names the catalog doesn't know)."""
    mine, others = sections_for(ProjectFacts(project, technologies))
    if not mine and not others:
        return NONE_YET
    if project is not None:
        head = f'# Coding standards for {project.name} ({project.slug})'
    else:
        head = f'# Coding standards for a project using {", ".join([t.name for t in technologies] + list(unknown))}'
    intro = [f'{len(mine)} of the {len(mine) + len(others)} sections are for it. Follow them.']
    if unknown:
        intro.append(f'No section is about {", ".join(unknown)}: not in the catalog.')
    if others:
        intro.append('The others are for other projects: '
                     + ', '.join(f'{s.title} (`{s.slug}`)' for s in others)
                     + '. get_standards with `section` reads one.')
    return '\n\n'.join([head, ' '.join(intro)] + [section(s) for s in mine]) + '\n'
