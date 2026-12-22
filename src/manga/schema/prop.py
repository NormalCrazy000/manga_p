"""Schema delle schede oggetto (props/<id>.yaml), base anche della scheda personaggio."""

from pydantic import Field

from manga.schema import Id, SchemaModel


class Lora(SchemaModel):
    """LoRA approvata di un personaggio o oggetto; scritta da `manga lora approve` (punto 6)."""

    name: str
    version: int = Field(ge=1)
    trigger: str
    weight: float = 1.0


class Prop(SchemaModel):
    """Scheda di un oggetto ricorrente: il suo aspetto resta fisso in tutte le vignette."""

    id: Id
    name: str
    # Tag stile Danbooru dei tratti fissi; senza, l'aspetto non è riproducibile.
    appearance: list[str] = Field(min_length=1)
    marks: list[str] = []
    negative: list[str] = []
    # Vuota finché la LoRA non è addestrata e approvata.
    lora: Lora | None = None
    canonical_image: str | None = None
