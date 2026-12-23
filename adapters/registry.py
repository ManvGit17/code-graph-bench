"""Every tool in the benchmark, in the order of docs/tools.md. prism is the extra row."""
from code_review_graph import CodeReviewGraph
from codebase_memory import CodebaseMemory
from codegraph import CodeGraph
from gitnexus import GitNexus
from graphify import Graphify
from prism import Prism
from repowise import Repowise
from serena import Serena

ADAPTERS = {a.name: a for a in (Graphify, CodeGraph, CodebaseMemory, GitNexus, CodeReviewGraph,
                                Serena, Repowise, Prism)}
EXTRA_ROW = "prism"
