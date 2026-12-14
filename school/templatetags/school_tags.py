from django import template

register = template.Library()

@register.filter
def field_value(obj, name):
    value = getattr(obj, name, "")
    if callable(value):
        try: value = value()
        except TypeError: return ""
    if value is None: return "—"
    if isinstance(value, bool): return "Ha" if value else "Yo‘q"
    return value

@register.filter
def submission_count(homework):
    return homework.submissions.count()
