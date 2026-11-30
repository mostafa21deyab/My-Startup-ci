# Preserve observations independently of explanations

Embodiq Edge records source reports with their identity, typed values, available source/server timestamps, collector receive time, and quality. Missing or bad-quality evidence remains visible, and collection failures are stored separately from signal observations. We choose this over a table of only the latest normalized machine state because discarded evidence cannot be reconstructed later; explanations can be added separately without rewriting the reports on which they depend.

For this experiment, raw observation means the decoded OPC UA DataValue serialized without deriving a diagnosis, not original network packet capture. Source identity includes the configured source, endpoint, namespace URI, and node identifier; an endpoint address alone is not authenticated machine identity. There is no claim of complete change capture, atomic snapshots across signals, synchronized clocks, or exactly-once delivery.
