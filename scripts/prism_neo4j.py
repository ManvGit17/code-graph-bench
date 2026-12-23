"""Index a folder into Neo4j with prism's own indexer and ask who calls some symbols.

prism's CLI only writes to Neo4j when Postgres (with pgvector) is up too, even with
--no-embed. This uses the same two library calls the CLI makes, minus the Postgres
ledger. Run with prism's own interpreter:

    <prism venv>/python scripts/prism_neo4j.py <folder> <repo-id> <symbol> [...]
"""
import sys
from pathlib import Path

from prism.indexer.pipeline import index_repository
from prism.store.neo4j_store import Neo4jGraphStore

folder, repo_id, symbols = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
graph = Neo4jGraphStore.from_settings()
try:
    report = index_repository(folder, repo_id, graph)
    print(graph.stats(repo_id), f"skipped={len(report.skipped)}")
    for symbol in symbols:
        for node in graph.lookup(repo_id, symbol):
            print("callers of", node.qualified_name)
            for related in graph.callers(repo_id, node.qualified_name):
                print("   ", related)
finally:
    graph.close()
