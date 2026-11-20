from django import template

from evaluations.rating_scale import rating_label
from evaluations.surveys import survey_choice_suffix

register = template.Library()


@register.filter
def rating_text(value, arg=5):
    """A number shows '4 - Good'. Pass the semester's label dict to use custom words."""
    if isinstance(arg, dict):
        return rating_label(value, labels=arg)
    return rating_label(value, arg)


@register.simple_tag
def survey_suffix(field, value):
    """The words after a survey number, from the same list the committee page uses."""
    return survey_choice_suffix(field, value)
