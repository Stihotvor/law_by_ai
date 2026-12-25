"""Knowledge graph: laws, their articles and the links between them."""

from agents.knowledge_graph.agent import LINK_TYPES, KnowledgeGraphAgent
from agents.knowledge_graph.extraction import Extraction, extract_links

__all__ = ["LINK_TYPES", "Extraction", "KnowledgeGraphAgent", "extract_links"]
