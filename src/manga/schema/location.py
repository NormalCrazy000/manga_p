"""Schema delle schede luogo (locations/<id>.yaml)."""

from pydantic import Field

from manga.schema import Id, SchemaModel


class Location(SchemaModel):
    """Scheda di un luogo: tag descrittivi e immagini di riferimento facoltative."""

    id: Id
    name: str
    tags: list[str] = Field(min_length=1)
    # Percorsi relativi alla cartella del progetto, usati con IP-Adapter: le vignette usano il primo.
    references: list[str] = []
