"""Load existing EO ontologies and SHACL shapes on top of the SAR ontology (FR-A6).

Both go through Juuri: import_turtle() for OWL/Turtle and import_shacl() for shapes.
Both need rdflib (pip install juSAR[rdf]).
"""

from pathlib import Path
from typing import Optional, Sequence, Union

from juuri import Module, OntologyImport, Schema, SchemaError, ShaclImport, TripleStore, import_shacl, import_turtle

PathLike = Union[str, Path]


def as_module(imported: Schema, name: str, base: Schema, requires: Sequence[str] = ("sar",)) -> Module:
    """Turn an imported Schema into a Module that layers on `base`.

    Classes and relations `base` already has are left to it. An imported
    parent, (domain, range) or rule that differs from `base` raises
    SchemaError, so nothing is silently dropped.
    """
    for cls in sorted(imported.classes & base.classes):
        parent = imported.subclasses.get(cls)
        if parent is not None and parent != base.subclasses.get(cls):
            raise SchemaError(f"imported class '{cls}' has parent '{parent}', "
                              f"but the base schema gives '{base.subclasses.get(cls)}'")
    for rel in sorted(set(imported.relations) & set(base.relations)):
        if imported.relations[rel] != base.relations[rel]:
            raise SchemaError(f"imported relation '{rel}' is {imported.relations[rel]}, "
                              f"but the base schema has {base.relations[rel]}")
        rule = imported.rules.get(rel)
        if rule is not None and rule != base.rules.get(rel):
            raise SchemaError(f"imported relation '{rel}' has rule '{rule}', "
                              f"but the base schema gives '{base.rules.get(rel)}'")
    classes = sorted(imported.classes - base.classes)
    relations = {r: pair for r, pair in imported.relations.items() if r not in base.relations}
    rules = {r: rule for r, rule in imported.rules.items() if r not in base.relations}
    subclasses = {c: p for c, p in imported.subclasses.items() if c in classes}
    return Module(name, classes, relations, rules, subclasses, dict(imported.constraints),
                  list(imported.disjoint), requires)


def load_turtle(kg: TripleStore, name: str, path: Optional[PathLike] = None, data: Optional[str] = None,
                strict: bool = True, requires: Sequence[str] = ("sar",)) -> OntologyImport:
    """Import an OWL/Turtle ontology and load it into `kg` as a module named `name`.

    Classes are matched to the SAR ontology by name (rdfs:label or the last part of the IRI).
    Returns Juuri's OntologyImport, whose `skipped` lists what was not imported (strict=False).
    """
    if kg.schema is None:
        raise SchemaError("the store has no schema; create it with the SAR module first")
    imported = import_turtle(path=path, data=data, strict=strict)
    kg.load_module(as_module(imported.schema, name, kg.schema, requires))
    return imported


def load_shacl(kg: TripleStore, path: Optional[PathLike] = None, data: Optional[str] = None,
               strict: bool = True) -> ShaclImport:
    """Import SHACL shapes as constraints on `kg`'s schema and switch `kg` to it."""
    if kg.schema is None:
        raise SchemaError("the store has no schema; create it with the SAR module first")
    result = import_shacl(kg.schema, path=path, data=data, strict=strict)
    kg.migrate(result.schema)
    return result
