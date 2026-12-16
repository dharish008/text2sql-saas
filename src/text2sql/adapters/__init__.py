"""Adapters: code that talks to the outside world (databases, vendor libraries).

Adapters receive plain values (host, port, ...) from create_app() and never read
settings themselves. They may import core, but not api or config.
"""
