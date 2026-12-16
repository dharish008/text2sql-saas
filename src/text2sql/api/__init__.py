"""HTTP layer and composition root.

create_app() lives here: it is the only place that knows every concrete class,
reads settings and wires adapters into core. May import everything below it.
"""
