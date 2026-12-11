"""Everything about the trace information in emtrace sections (pure bytes).

- :mod:`.type_tree`: the type trees described by trace and packet-header records
- :mod:`.records`: the record parser (framing, ``MGIC``, ``TRCE``, ``PHDR``)
- :mod:`.export`: exporting trace information as JSON dicts, and loading it back
- :mod:`.inspector`: validating and summarizing raw section bytes
"""
