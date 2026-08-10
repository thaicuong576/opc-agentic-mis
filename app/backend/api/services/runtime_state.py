from opc_mis.runtime_events import RuntimeEvent


# Ephemeral event buffers speed up live streaming; the persistence store remains
# the durable source of truth after a process restart.
RUN_EVENTS: dict[str, list[RuntimeEvent]] = {}
RUN_TRACE_IDS: dict[str, str] = {}
