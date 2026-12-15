"""juSAR - Juuri for SAR and SAtellite data."""
from juuri import OllamaEmbedder, OllamaLLM

from .conflicts import Dismissed, SarConflict, SarConflictReport, conflicts
from .context import Citer, cite, context, to_context
from .coverage import CoverageError, CoverageIndex, Scene, coverage
from .grounding import Contradiction, SarVerification, check_claim, check_claims, verify
from .lineage import Lineage, LineageError, impact, lineage
from .events import Detection, EventChain, EventError, event_chains
from .pairs import Pair, PairError, Pairs, insar_pairs
from ._inferred import InternalsError
from .export import ontology_to_turtle, to_turtle, wkt_literal
from .reasoners import (Inference, Plugin, Reasoner, ReasonerError, ReasonerRun, plugins, reason,
                        reasoner_class, reasoner_runs, reasoners, remove_reasoner, rerun, stale_reasoners)
from .queries import QueryPromptError, SarOp, SarResult, ask, query, register_op
from .revisit import Gap, Revisit, Series, Visit, revisit
from .extract import ExtractPromptError, TextIngest, ingest_text, sar_llm
from .geo import Area, GeometryError, add_aoi, aoi, footprint_of, footprints, geometry_of
from .spatial import SpatialIndex, contains, geometry_for, intersects, spatial_filter, spatial_query, within
from .times import Span, TimeError, TimeIndex, time_filter, time_query, times_of
from .quantities import Quantity, QuantityError, add_value, range_filter, range_query, value_of, values_for
from .ontology import (SAR, MappingError, MigrationError, insar_pair_problems, is_insar_pair, load_shacl,
                       load_turtle, sar_schema, stac_class, stale_scenes, upgrade)
from .readers import (NisarError, ReaderError, SafeError, SafeIngest, StacError, StacIngest, ingest_nisar,
                      ingest_safe, ingest_stac, source_file)

__version__ = "0.2.0"
__all__ = ["SAR", "Citer", "cite", "context", "to_context", "CoverageError", "CoverageIndex", "Scene", "coverage", "Pair", "PairError", "Pairs", "insar_pairs",
           "Lineage", "LineageError", "impact", "lineage",
           "Contradiction", "SarVerification", "check_claim", "check_claims", "verify",
           "Dismissed", "SarConflict", "SarConflictReport", "conflicts", "Gap", "Revisit", "Series", "Visit", "revisit",
           "Detection", "EventChain", "EventError", "event_chains",
           "Inference", "Plugin", "Reasoner", "ReasonerError", "ReasonerRun", "plugins", "reason",
           "reasoner_class", "reasoner_runs", "reasoners", "remove_reasoner", "rerun", "stale_reasoners",
           "InternalsError", "ontology_to_turtle", "to_turtle", "wkt_literal",
           "QueryPromptError", "SarOp", "SarResult", "ask", "query", "register_op", "Area", "GeometryError", "add_aoi", "aoi", "footprint_of", "footprints", "geometry_of",
           "SpatialIndex", "contains", "geometry_for", "intersects", "spatial_filter", "spatial_query", "within",
           "Span", "TimeError", "TimeIndex", "time_filter", "time_query", "times_of",
           "Quantity", "QuantityError", "add_value", "range_filter", "range_query", "value_of", "values_for",
           "ExtractPromptError", "MappingError", "MigrationError", "NisarError", "OllamaEmbedder",
           "OllamaLLM", "ReaderError", "SafeError", "SafeIngest", "StacError", "StacIngest", "TextIngest",
           "ingest_nisar", "ingest_safe",
           "ingest_stac", "ingest_text", "insar_pair_problems", "is_insar_pair", "load_shacl", "load_turtle",
           "sar_llm", "sar_schema", "source_file", "stac_class", "stale_scenes", "upgrade"]
