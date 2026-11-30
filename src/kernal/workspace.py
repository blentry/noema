"""Register the distributed component library in an empty local workspace."""


def initialize_workspace(store):
    """Publish definitions only. Qualification is an explicit engineering operation."""

    def registered():
        return store.db.execute("SELECT 1 FROM settings WHERE key='registered_library'").fetchone()

    if registered():
        return
    from kernal_library import catalog

    with store.writer(), store.transaction():
        if registered():
            return
        catalog.register(store)
        store.db.execute("INSERT INTO settings VALUES('registered_library',?)", (store.snapshot(),))
