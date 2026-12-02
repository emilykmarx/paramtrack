"""The evidence matrices' row labels (matrix.py), in a module of its own so that tools without pandas (e.g.
pmtool/extra_info_lookup.py) can use them"""


def short_section(s):
    """A row label: the section without its top-level key (the first column names it) and with a shorter
    Unmarshaler, e.g. `alerting.alertmanagers.oauth2 @ .../common/config.OAuth2` => `alertmanagers.oauth2 @
    config.OAuth2`; `@ config.X` alone for the top-level key's own section"""
    parent, _, unm = s.partition(" @ ")
    unm = unm.rsplit("/", 1)[-1]
    if not parent:
        return f"(top level) @ {unm}"
    rest = parent.partition(".")[2]
    return f"{rest} @ {unm}" if rest else f"@ {unm}"
