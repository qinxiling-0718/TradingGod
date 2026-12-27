"""Live source adapters are added here when a dataset is connected.

The contract is ``tg.ingest.base.SourceAdapter``. Adapters must emit canonical
columns and never write directly to L1 tables; the catalog/validation path does
that.
"""
