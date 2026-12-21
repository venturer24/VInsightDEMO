"""Pure calculations used by promo/bundle impact tracking."""


def percentage_change(before, after):
    if before in (None, 0):
        return None
    return round((float(after or 0) - float(before)) / float(before) * 100, 2)


def descriptive_status(delta, label):
    if delta is None:
        return "belum_terukur"
    if delta > 0:
        return f"{label}_naik"
    if delta < 0:
        return f"{label}_turun"
    return f"{label}_tetap"
