from django import template

from evaluations.rating_scale import rating_label
from evaluations.surveys import survey_choice_suffix

register = template.Library()


@register.filter
def rating_text(value, maximum=5):
    return rating_label(value, maximum)


@register.simple_tag
def survey_suffix(field, value):
    """The words after a survey number, from the same list the committee page uses."""
    return survey_choice_suffix(field, value)
