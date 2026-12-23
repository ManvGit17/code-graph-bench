"""Where the corpus clones are (the pinned folders Track A reads)."""
import make_tasks


def corpus_clone(repo):
    from pathlib import Path
    for language, names in make_tasks.CORPUS.items():
        if repo in names:
            return Path(make_tasks.CORPUS_ROOT) / language / names[repo]
    raise KeyError(repo)
