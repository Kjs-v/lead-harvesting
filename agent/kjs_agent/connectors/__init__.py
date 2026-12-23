from .directory import DirectoryConnector
from .fairs import FairConnector
from .feeds import FeedConnector
from .osm import OSMConnector
from .searxng import SearxngConnector
from .wikidata import WikidataConnector

CONNECTORS = {c.name: c for c in (OSMConnector(), WikidataConnector(), SearxngConnector(), DirectoryConnector(),
                                    FeedConnector(), FairConnector())}
