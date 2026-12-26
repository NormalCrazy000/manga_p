"""Schema di project.yaml: impostazioni comuni a tutto il manga."""

from typing import Literal

from pydantic import Field, field_validator, model_validator

from manga.schema import SchemaModel

_MM_PER_INCH = 25.4


class PageFormat(SchemaModel):
    """Formato fisico della pagina; default B6 (128×182 mm) a 600 dpi."""

    width_mm: float = Field(128, gt=0)
    height_mm: float = Field(182, gt=0)
    dpi: int = Field(600, gt=0)
    # Distanza delle vignette dal bordo della pagina; se manca, quella del template di layout.
    margin_mm: float | None = Field(None, ge=0)
    # Spessore del bordo nero delle vignette.
    border_mm: float = Field(0.5, ge=0)

    @model_validator(mode="after")
    def _margin_fits(self) -> "PageFormat":
        """Tra i margini deve restare spazio per le vignette."""
        if self.margin_mm is not None and 2 * self.margin_mm >= min(self.width_mm, self.height_mm):
            raise ValueError("margin_mm troppo grande per la pagina")
        return self

    def size_px(self) -> tuple[int, int]:
        """Dimensioni della pagina in pixel alla risoluzione di stampa."""
        return (
            round(self.width_mm / _MM_PER_INCH * self.dpi),
            round(self.height_mm / _MM_PER_INCH * self.dpi),
        )


class Fonts(SchemaModel):
    """File di font (in assets/fonts/) per ogni tipo di battuta."""

    # Comic Neue e non Anime Ace: la licenza di Anime Ace vieta di distribuirlo con il repo.
    speech: str = "ComicNeue-Regular.ttf"
    thought: str = "ComicNeue-Italic.ttf"
    shout: str = "ComicNeue-Bold.ttf"
    narration: str = "ComicNeue-Regular.ttf"


class Project(SchemaModel):
    """Contenuto di project.yaml."""

    title: str
    # `color` fa già parte dello schema per non doverlo cambiare in futuro,
    # ma la pipeline per ora sa fare solo bianco e nero.
    style: Literal["bw", "color"] = "bw"
    reading_direction: Literal["rtl", "ltr"] = "rtl"
    page: PageFormat = Field(default_factory=PageFormat)
    # Nome del checkpoint in models.yaml.
    checkpoint: str = "noobai-xl-1.1"
    variants: int = Field(4, ge=1)
    auto_review: bool = False
    # Intensità dei retini: 0 = grigi originali, 1 = i grigi medi diventano punti neri su bianco.
    screentone: float = Field(1.0, ge=0, le=1)
    fonts: Fonts = Field(default_factory=Fonts)

    @field_validator("style")
    @classmethod
    def _bw_only(cls, v: str) -> str:
        """Rifiuta `color` finché non è supportato."""
        if v == "color":
            raise ValueError("stile color non ancora supportato: usa bw")
        return v
