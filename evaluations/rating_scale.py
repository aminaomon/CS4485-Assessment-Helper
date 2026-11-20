"""Shared wording for observation ratings.

The scale is locked at 5: 1 is Very poor and 5 is Excellent.
Survey questions keep their own words (ease and satisfaction).
"""

RATING_MAXIMUM = 5
RATING_LABELS = {1: "Very poor", 2: "Poor", 3: "Fair", 4: "Good", 5: "Excellent"}


def _words(labels):
    words = dict(RATING_LABELS)
    if not isinstance(labels, dict):
        return words
    for number in range(1, RATING_MAXIMUM + 1):
        word = labels.get(str(number), labels.get(number))
        if isinstance(word, str) and word.strip():
            words[number] = word.strip()
    return words


def rating_options(maximum=RATING_MAXIMUM, labels=None):
    """Choices for a rating dropdown. Full words at 5; only the ends otherwise."""
    words = _words(labels)
    try:
        maximum = int(maximum)
    except (TypeError, ValueError):
        maximum = RATING_MAXIMUM
    if maximum == RATING_MAXIMUM:
        return [(number, f"{number} - {words[number]}") for number in range(1, RATING_MAXIMUM + 1)]
    options = []
    for number in range(1, maximum + 1):
        if number == 1:
            options.append((number, f"{number} - {words.get(1, 'Very poor')}"))
        elif number == maximum:
            options.append((number, f"{number} - {words.get(number, 'Excellent')}"))
        else:
            options.append((number, str(number)))
    return options


def rating_label(value, maximum=RATING_MAXIMUM, labels=None):
    """Display text for a stored rating, such as '4 - Good'."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return "" if value in (None, "") else str(value)
    return dict(rating_options(maximum, labels)).get(number, str(number))
