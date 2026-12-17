"""Move an agent's persisted namespace, retaining an independent session backup."""

import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

from kohakuterrarium.session.vault.io import key_text

TABLES = ("events", "state", "conversation", "turn_rollup", "subagents")


def renamed(value, old, new):
    if isinstance(value, str) and (value == old or value.startswith(old + ":")):
        return new + value[len(old) :]
    return value


def rename_namespace(store, old, new):
    """Run on the store's affinity thread while every group member is idle."""
    store.flush()
    moves = []
    for table_name in TABLES:
        table = getattr(store, table_name)
        # Reject even abandoned historical namespaces rather than overwrite them.
        if new in table or next(iter(table.keys(prefix=new + ":")), None) is not None:
            raise ValueError(
                "This name already has session history; choose another name"
            )
        keys = list(table.keys(prefix=old + ":"))
        if old in table:
            keys.append(old)
        for key in keys:
            text = key_text(key)
            value = table[key]
            updated = value
            if (
                table_name == "turn_rollup"
                and isinstance(value, dict)
                and value.get("agent") == old
            ):
                updated = {**value, "agent": new}
            moves.append((table, text, renamed(text, old, new), value, updated))

    metadata = []
    for key in ("agents", "viewer_default_agent"):
        if key in store.meta:
            value = store.meta[key]
            updated = (
                [renamed(item, old, new) for item in value]
                if isinstance(value, list)
                else renamed(value, old, new)
            )
            metadata.append((key, value, updated))
    search = []
    offset = 0
    while store.fts is not None:
        ids = store.fts.keys(limit=1000, offset=offset)
        if not ids:
            break
        for identifier in ids:
            _, value = store.fts.get_by_id(identifier)
            if isinstance(value, dict) and renamed(
                value.get("agent"), old, new
            ) != value.get("agent"):
                updated = dict(value)
                for field in ("agent", "event_key"):
                    updated[field] = renamed(value.get(field), old, new)
                search.append((identifier, value, updated))
        offset += len(ids)

    backup_dir = Path.home() / ".local/state/kohakuterrarium-local-cli/session-backups"
    backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    backup = backup_dir / (uuid.uuid4().hex + ".kohakutr")
    with closing(
        sqlite3.connect(Path(store._path).resolve().as_uri() + "?mode=ro", uri=True)
    ) as source:
        with closing(sqlite3.connect(backup)) as destination:
            source.backup(destination)
    backup.chmod(0o600)

    try:
        # Write destinations first; the original rows remain intact until all copies exist.
        for table, _, destination, _, value in moves:
            table[destination] = value
        for key, _, value in metadata:
            store.meta[key] = value
        for identifier, _, value in search:
            store.fts.update(identifier, value=value)
        for table, source, _, _, _ in moves:
            table.delete(source)
        store.flush()
    except BaseException:
        for table, source, destination, value, _ in reversed(moves):
            table[source] = value
            table.delete(destination)
        for key, value, _ in metadata:
            store.meta[key] = value
        for identifier, value, _ in search:
            store.fts.update(identifier, value=value)
        store.flush()
        raise
    finally:
        store._event_seq.clear()
        store._subagent_runs.clear()
        store._restore_counters()
    return str(backup)
