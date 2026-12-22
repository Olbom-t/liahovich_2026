from django import template
from django.utils.formats import number_format

register = template.Library()


@register.filter
def pct(x):
    return "н/д" if x is None or x == "" else number_format(100 * x, 2) + " %"


@register.filter
def pp(x):
    return "н/д" if x is None or x == "" else number_format(100 * x, 2) + " п. п."


@register.filter
def coeff(x):
    return "н/д" if x is None or x == "" else number_format(x, 3)
