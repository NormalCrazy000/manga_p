"""Schema delle pagine (pages/pNNN.yaml): lo storyboard vignetta per vignetta."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from manga.schema import Id, SchemaModel

# Valori fissi, così un refuso viene segnalato invece di finire nel prompt.
Shot = Literal["close-up", "medium", "wide", "full-body", "over-shoulder"]
Angle = Literal["eye-level", "from-above", "from-below", "dutch"]
Anchor = Literal[
    "top-left", "top", "top-right", "left", "center", "right", "bottom-left", "bottom", "bottom-right"
]

Unit = Annotated[float, Field(ge=0, le=1)]


class PanelCharacter(SchemaModel):
    """Personaggio presente in una vignetta."""

    id: Id
    # Obbligatorio se la scheda ha outfit: lo verifica il caricamento del progetto.
    outfit: str | None = None
    expression: str | None = None
    # Nome di una posa della libreria (assets/poses/) oppure testo libero.
    pose: str | None = None
    position: Literal["left", "center", "right"] = "center"


class Dialogue(SchemaModel):
    """Battuta di una vignetta."""

    speaker: Id | None = None
    type: Literal["speech", "thought", "shout", "narration"] = "speech"
    text: str = Field(min_length=1)
    # Se indicato sostituisce il posizionamento automatico del balloon (punto 10).
    anchor: Anchor | None = None

    @model_validator(mode="after")
    def _speaker_required(self) -> "Dialogue":
        """Solo la narrazione può non avere chi parla."""
        if self.speaker is None and self.type != "narration":
            raise ValueError(f"una battuta {self.type} richiede speaker")
        return self


class Panel(SchemaModel):
    """Vignetta: cosa si vede nella cella `cell` del layout."""

    # Numero della cella nel layout, contando in ordine di lettura da 1.
    cell: int = Field(ge=1)
    shot: Shot
    angle: Angle = "eye-level"
    characters: list[PanelCharacter] = []
    props: list[Id] = []
    location: Id | None = None
    prompt_extra: str = ""
    negative_extra: str = ""
    # Se manca, il seed si deriva da progetto, pagina e vignetta (punto 3).
    seed: int | None = Field(None, ge=0)
    # Punto dell'immagine (x, y da 0 a 1) da tenere al centro quando si ritaglia nella cella.
    focus: tuple[Unit, Unit] = (0.5, 0.5)
    # false: la vignetta conserva i suoi grigi.
    screentone: bool = True
    dialogues: list[Dialogue] = []


class Page(SchemaModel):
    """Contenuto di una pagina: layout e vignette."""

    layout: str
    panels: list[Panel] = Field(min_length=1)
