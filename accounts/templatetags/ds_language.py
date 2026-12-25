from django import template
from accounts.ds_localization import get_language, translate_ui

register = template.Library()


@register.simple_tag(takes_context=True)
def ds_lang(context):
    return get_language(context.get("request"))


@register.simple_tag(takes_context=True)
def ds_text(context, value):
    return translate_ui(context.get("request"), value)


@register.simple_tag(takes_context=True)
def ds_widget(context, bound):
    """Translate only widget presentation, not choice values or model names."""
    from copy import copy
    from django.forms import BoundField, ChoiceField, ModelChoiceField, ModelMultipleChoiceField
    request = context.get("request")
    if not isinstance(bound, BoundField) or get_language(request) != "km":
        return bound
    widget = copy(bound.field.widget)
    widget.attrs = dict(widget.attrs)
    for key in ("placeholder", "title", "aria-label"):
        if key in widget.attrs:
            widget.attrs[key] = translate_ui(request, widget.attrs[key])
    # ModelChoice labels are real entity names: leave them unchanged.
    if isinstance(bound.field, ChoiceField) and not isinstance(bound.field, (ModelChoiceField, ModelMultipleChoiceField)):
        def local_choices(choices):
            for value, label in choices:
                if isinstance(label, (tuple, list)):
                    yield value, list(local_choices(label))
                else:
                    yield value, translate_ui(request, label)
        widget.choices = list(local_choices(bound.field.choices))
    return bound.as_widget(widget=widget)
