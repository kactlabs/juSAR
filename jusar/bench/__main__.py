"""python -m jusar.bench: run the SAR retrieval benchmark (FR-E4)."""

import argparse
import json
import sys
from typing import List, Optional

from juuri import OllamaEmbedder

from . import TrigramEmbedder, gold, run


def main(argv: Optional[List[str]] = None, embedder=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jusar.bench",
                                     description="Score retrieval on the juSAR SAR gold question set.")
    parser.add_argument("--model", help="Ollama embedding model, e.g. nomic-embed-text")
    parser.add_argument("--host", default="http://localhost:11434", help="Ollama server")
    parser.add_argument("--baseline", action="store_true",
                        help="use the character-trigram baseline instead of a model (no Ollama needed)")
    parser.add_argument("--tokens", type=int, default=2000, help="context token budget")
    parser.add_argument("--seeds", type=int, help="retrieve(): seed entities")
    parser.add_argument("--hops", type=int, help="retrieve(): hops to expand")
    parser.add_argument("--category", action="append", help="only this category (repeatable)")
    parser.add_argument("--json", metavar="PATH", help="also write every metric to this JSON file")
    parser.add_argument("--list", action="store_true", help="list the gold cases and exit")
    args = parser.parse_args(argv)
    try:
        cases = gold(args.category)
    except ValueError as e:
        parser.error(str(e))

    if args.list:
        for case in cases:
            print(f"{case['id']:<18}{case['question']}")
        return 0
    if embedder is None:
        if args.baseline == bool(args.model):
            parser.error("give either --model or --baseline")
        embedder = TrigramEmbedder() if args.baseline else OllamaEmbedder(args.model, host=args.host)
    retrieve = {k: v for k, v in (("seeds", args.seeds), ("hops", args.hops)) if v is not None}
    result = run(embedder, tokens=args.tokens, categories=args.category, **retrieve)
    label = "character-trigram baseline (no language model)" if args.baseline else (args.model or "custom embedder")
    print(f"embedder: {label}")
    print(result.summary())
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"embedder": label, **result.to_dict()}, f, indent=1)
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
